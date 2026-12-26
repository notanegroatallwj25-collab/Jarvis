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
                    return f"{path}\n{'-' * 60}\n" + (lambda code: code if len(code) <= 8000 else code[:8000] + f"\n... CUT: {len(code) - 8000} more characters. Open the file to read the rest before you approve.")(f.read())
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


def _mcp(fn, *a):
    from core import mcp_client
    try:
        return getattr(mcp_client, fn)(*a)
    except (LookupError, ValueError, mcp_client.SetupError) as e:
        raise ToolError(str(e).strip("'\""))


def _mcp_host(name):
    from urllib.parse import urlsplit
    from core import mcp_client
    try:
        return urlsplit(str(mcp_client.find(name).cfg.get("url") or "")).hostname or "a program on this PC"
    except LookupError:
        return "unknown server"


@tool("mcp_login", "Log in to an MCP server that needs it, only when he asks for that. Opens the service's own login page in his browser and waits up to 5 minutes; he types everything himself.",
      {"server": S("name of the MCP server")}, risk=CONFIRM, describe=lambda a: f"open the login page of the MCP server {a.get('server')} ({_mcp_host(a.get('server', ''))})")
def mcp_login(server):
    from core import mcp_login as login
    try:
        s = _mcp("log_in", server)
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(login.explain(e) + ". An older login was not changed.")
    if s.status != "running":
        raise ToolError(f"the login worked, but {s.name} is not connected: {s.error or s.status}")
    return f"Logged in. {s.name} is connected with {len(s.tools)} tools."


@tool("mcp_logout", "Log out of an MCP server: the saved login is deleted here and cancelled at the service.", {"server": S("name of the MCP server")}, risk=CONFIRM,
      describe=lambda a: f"log out of the MCP server {a.get('server')}")
def mcp_logout(server):
    try:
        revoked = _mcp("log_out", server)
    except ToolError:
        raise
    except Exception as e:
        from core import mcp_login as login
        raise ToolError(login.explain(e))
    return "Logged out." + ("" if revoked else " The login is deleted here, but the service did not confirm that it is cancelled there: he can remove 'Jarvis' in his account settings of that service.")


@tool("mcp_test", "Test the connection to an MCP server: settings, login, answer time, tools.", {"server": S("name of the MCP server")})
def mcp_test(server):
    steps = _mcp("test", server)
    return ("All fine. " if all(ok for _, ok, _ in steps) else "Not working. ") + "; ".join(f"{step}: {'ok' if ok else 'PROBLEM'}, {detail}" for step, ok, detail in steps)


def _mcp_change(a):
    what = f"tool {a.get('tool')} of the MCP server {a.get('server')}" if a.get("tool") else f"MCP server {a.get('server')}"
    return {"allow": f"let the {what} run WITHOUT asking you", "ask": f"ask you before every use of the {what}", "strong": f"ask for a strong yes before every use of the {what}",
            "off": f"switch the {what} off"}.get(a.get("level"), f"change what the {what} may do")


@tool("mcp_permission", "Set what an MCP server or one of its tools may do, only when he asks for that. off = not usable, strong = needs a strong yes, ask = asks each time, "
      "allow = without asking (single tools only).", {"server": S("name of the MCP server"), "level": {"type": "string", "enum": ["off", "strong", "ask", "allow"]}, "tool": S("one tool; leave out for the whole server")},
      required=["server", "level"], risk=DANGEROUS, describe=_mcp_change, details=_mcp_change)
def mcp_permission(server, level, tool=""):
    s = _mcp("permit", server, level, tool)
    return f"Done: {_mcp_change({'server': s.name, 'level': level, 'tool': tool})}."
