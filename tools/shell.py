"""PowerShell. DANGEROUS: the exact command is shown and needs 'yes confirm'."""
import subprocess
from core.permissions import DANGEROUS
from core.tool_registry import tool

@tool("run_powershell", "Run a PowerShell command. Only when no other tool can do the job.",
      {"command": {"type": "string", "description": "PowerShell command"}}, risk=DANGEROUS,
      describe=lambda a: f"run this PowerShell command: {a.get('command')}")
def run_powershell(command):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True,
                       timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
    return ((r.stdout + r.stderr).strip()[:1500]) or "Done, no output."