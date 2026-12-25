"""MCP client: tools from existing MCP servers appear as Jarvis tools.

config.yaml:
    mcp_servers:
    - name: files                      # short name; tools appear as mcp_files_<tool>
      command: npx
      args: ["-y", "@modelcontextprotocol/server-filesystem", "C:\\Users\\you\\Documents"]
      default_risk: CONFIRM            # risk for every tool of this server (default CONFIRM)
      risk: { read_file: SAFE, list_directory: SAFE }   # per tool
      enabled: true

Every MCP tool still goes through the permission gate like any other tool. Their results are treated as
untrusted data. Each server runs in its own background thread with its own event loop."""
import asyncio, re, threading
from core import config
from core import tool_registry as registry
from core.logger import log_action

servers = {}          # name -> Server


class Server:
    def __init__(self, cfg):
        self.cfg = cfg
        self.name = re.sub(r"[^a-z0-9_]+", "_", str(cfg.get("name", "server")).lower())
        self.status, self.error, self.tools = "starting", "", []
        self.loop = asyncio.new_event_loop()
        self.session = None
        self._ready = threading.Event()
        self._stop = None

    def start(self):
        threading.Thread(target=self._thread, daemon=True, name=f"mcp-{self.name}").start()
        self._ready.wait(float(self.cfg.get("start_timeout", 40)))
        if self.status == "starting":
            self.status, self.error = "failed", "did not start in time"

    def _thread(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._main())
        except Exception as e:
            self.status, self.error = "failed", f"{type(e).__name__}: {e}"
            log_action("MCP_ERROR", f"{self.name}: {e}")
        finally:
            self._ready.set()
            registry.unregister_source("mcp:" + self.name)

    async def _main(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=self.cfg["command"], args=[str(a) for a in self.cfg.get("args", [])],
                                       env=self.cfg.get("env"), cwd=self.cfg.get("cwd"))
        self._stop = asyncio.Event()
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                self.session = session
                listed = await session.list_tools()
                self._register(listed.tools)
                self.status = "running"
                self._ready.set()
                await self._stop.wait()

    def _register(self, tools):
        default = str(self.cfg.get("default_risk", "CONFIRM")).upper()
        per_tool = {k: str(v).upper() for k, v in (self.cfg.get("risk") or {}).items()}
        for t in tools:
            jname = f"mcp_{self.name}_{re.sub(r'[^a-zA-Z0-9_]+', '_', t.name)}"[:64]
            schema = t.input_schema or {}
            props = schema.get("properties") or {}
            risk = per_tool.get(t.name, default)
            if risk not in ("SAFE", "CONFIRM", "DANGEROUS"):
                risk = "CONFIRM"
            registry.register(jname, f"(MCP server {self.name}) {t.description or t.name}", props, risk,
                              self._caller(t.name), "mcp:" + self.name, required=schema.get("required", []),
                              describe=lambda a, n=t.name: f"use the {self.name} MCP tool {n} with {a}")
            self.tools.append((jname, risk))
        log_action("MCP", f"{self.name}: {len(tools)} tools")

    def _caller(self, tool_name):
        def call(**args):
            timeout = float(self.cfg.get("call_timeout", 60))
            fut = asyncio.run_coroutine_threadsafe(self.session.call_tool(tool_name, args), self.loop)
            result = fut.result(timeout)
            parts = []
            for c in getattr(result, "content", None) or []:
                text = getattr(c, "text", None)
                parts.append(text if text is not None else f"[{getattr(c, 'type', 'content')}]")
            if getattr(result, "structured_content", None) and not parts:
                parts.append(str(result.structured_content))
            out = "\n".join(parts)[:8000] or "(no output)"
            if getattr(result, "is_error", False):
                raise registry.ToolError(out)
            return out
        return call

    def stop(self):
        if self._stop is not None:
            self.loop.call_soon_threadsafe(self._stop.set)


def start_all():
    cfgs = [c for c in (config.get("mcp_servers", []) or []) if c.get("enabled", True)]
    for cfg in cfgs:
        if not cfg.get("command"):
            continue
        s = Server(cfg)
        servers[s.name] = s
        threading.Thread(target=s.start, daemon=True).start()       # never delay Jarvis's start-up
    if cfgs:
        print(f"Starting {len(cfgs)} MCP server(s) in the background.")


def summary():
    return [{"name": s.name, "status": s.status, "error": s.error, "tools": s.tools} for s in servers.values()]
