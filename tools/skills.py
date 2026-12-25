"""Self-written skills: Jarvis writes a new tool, tests it in the sandbox, shows you the code and its risk level,
and saves it to tools\\generated\\ ONLY after you say 'yes confirm'.

Steps the brain follows:  test_new_tool (sandbox test, safe)  ->  save_new_tool (DANGEROUS: you see the code)."""
import hashlib, os, re, textwrap
from core import sandbox
from core import tool_registry as registry
from core.config import ROOT
from core.permissions import DANGEROUS, LEVEL
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
GENERATED = os.path.join(ROOT, "tools", "generated")
_tested = {}          # code hash -> test result (only code that passed its test may be saved)

TEMPLATE = '''Write the tool like this (one file, one or more tools):

from core.tool_registry import tool, ToolError

@tool("word_count", "Count the words in a piece of text.", {"text": {"type": "string"}}, risk="SAFE")
def word_count(text):
    if not text.strip():
        raise ToolError("the text is empty")
    return f"{len(text.split())} words"
'''

HARNESS = r'''
import sys, types, json, traceback
reg = types.ModuleType("core.tool_registry")
class ToolError(Exception): pass
TOOLS = {}
def tool(name, description, params=None, risk="SAFE", **kw):
    def deco(f):
        TOOLS[name] = {"func": f, "risk": risk, "description": description, "params": params or {}}
        return f
    return deco
reg.tool, reg.ToolError, reg.TOOLS = tool, ToolError, TOOLS
core = types.ModuleType("core"); core.tool_registry = reg
perm = types.ModuleType("core.permissions"); perm.SAFE, perm.CONFIRM, perm.DANGEROUS = "SAFE", "CONFIRM", "DANGEROUS"
core.permissions = perm
sys.modules.update({"core": core, "core.tool_registry": reg, "core.permissions": perm})
import tool_under_test
print("TOOLS FOUND:", json.dumps({k: v["risk"] for k, v in TOOLS.items()}))
ns = {name: v["func"] for name, v in TOOLS.items()}
ns["ToolError"] = ToolError
try:
    exec(open("test_code.py", encoding="utf-8").read(), ns)
    print("TEST PASSED")
except Exception:
    traceback.print_exc()
    print("TEST FAILED")
'''


def _clean_name(name):
    n = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
    if not n or n[0].isdigit():
        raise ToolError("the file name must be letters, numbers and underscores")
    return n


def _declared_risks(code):
    return re.findall(r"""risk\s*=\s*["'](SAFE|CONFIRM|DANGEROUS)["']""", code) or ["SAFE"]


@tool("test_new_tool", "Write a NEW tool for Jarvis and test it in the sandbox (no internet, own folder, time "
      "limit). Use when no existing tool can do the job. " + TEMPLATE.replace("\n", " ") +
      " test_code calls the tool functions directly and uses assert; it must not need internet, screen or files "
      "outside its folder. After it passes, call save_new_tool with the same code.",
      {"file_name": S("python file name without .py, e.g. word_tools"), "code": S("the full tool file"),
       "test_code": S("python test, e.g. assert word_count('a b') == '2 words'")})
def test_new_tool(file_name, code, test_code):
    name = _clean_name(file_name)
    if os.path.exists(os.path.join(ROOT, "tools", name + ".py")):
        raise ToolError(f"a built-in tool file called {name} already exists; choose another name")
    needed, reasons = sandbox.min_risk(code)
    declared = _declared_risks(code)
    too_low = [r for r in declared if LEVEL[r] < LEVEL[needed]]
    folder = sandbox.new_folder()
    with open(os.path.join(folder, "tool_under_test.py"), "w", encoding="utf-8") as f:
        f.write(code)
    with open(os.path.join(folder, "test_code.py"), "w", encoding="utf-8") as f:
        f.write(test_code)
    with open(os.path.join(folder, "harness.py"), "w", encoding="utf-8") as f:
        f.write(HARNESS)
    r = sandbox.run(os.path.join(folder, "harness.py"), folder, timeout=30)
    passed = "TEST PASSED" in r["stdout"]
    existing = [t for t in re.findall(r"""@tool\(\s*["'](\w+)["']""", code) if t in registry.TOOLS
                and registry.TOOLS[t].source != "generated"]
    report = sandbox.describe_result(r)
    notes = [f"Risk needed by what the code uses: {needed}" + (f" (because of {', '.join(reasons[:6])})" if reasons else "")]
    if too_low:
        notes.append(f"PROBLEM: the code declares risk {', '.join(too_low)}, but it must be at least {needed}. Fix the risk.")
    if existing:
        notes.append(f"PROBLEM: these tool names already exist: {', '.join(existing)}. Rename them.")
    if passed and not too_low and not existing:
        _tested[hashlib.sha256(code.encode()).hexdigest()] = name
        notes.append("Test passed. Now call save_new_tool with exactly the same code; he will see it and decide.")
    else:
        notes.append("Not ready: fix the problems and test again." if passed else "The test failed: fix the code and test again.")
    return ("Error: " if not (passed and not too_low and not existing) else "") + report + "\n" + "\n".join(notes)


def _save_details(a):
    code = a.get("code", "")
    needed, reasons = sandbox.min_risk(code)
    return (f"New file: tools\\generated\\{a.get('file_name')}.py\nDeclared risk: {', '.join(_declared_risks(code))}"
            f"   (minimum from analysis: {needed})\n{'-' * 60}\n{code}")


@tool("save_new_tool", "Save a new tool that passed test_new_tool, so Jarvis can use it from now on. He sees the full "
      "code and the risk level and must approve.",
      {"file_name": S("same name as in test_new_tool"), "code": S("exactly the tested code"),
       "purpose": S("one sentence: what the new tool does")}, risk=DANGEROUS,
      describe=lambda a: f"add a new tool to myself: {a.get('purpose', a.get('file_name'))}", details=_save_details)
def save_new_tool(file_name, code, purpose=""):
    name = _clean_name(file_name)
    key = hashlib.sha256(code.encode()).hexdigest()
    if _tested.get(key) != name:
        raise ToolError("this exact code has not passed test_new_tool yet; test it first")
    os.makedirs(GENERATED, exist_ok=True)
    path = os.path.join(GENERATED, name + ".py")
    header = f'"""Written by Jarvis and approved by the user. Purpose: {purpose}"""\n'
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + code)
    before = set(registry.TOOLS)
    try:
        registry.load_file(path, "tools.generated." + name)
    except Exception as e:
        os.replace(path, path + ".broken")
        raise ToolError(f"it was saved but failed to load ({e}); I renamed it to {name}.py.broken")
    new = sorted(set(registry.TOOLS) - before)
    needed, _ = sandbox.min_risk(code)
    for n in new:                                         # never trust a declared risk below what the code uses
        t = registry.TOOLS[n]
        if LEVEL[t.risk] < LEVEL[needed]:
            t.risk = needed
    return f"Saved {path}. New tools available now: {', '.join(new) or '(none found)'}."


@tool("list_generated_tools", "List the tools Jarvis wrote himself (tools\\generated).")
def list_generated_tools():
    gen = [t for t in registry.TOOLS.values() if t.source == "generated"]
    return " | ".join(f"{t.name} [{registry.risk_of(t)}]: {t.description}" for t in gen) or "No self-written tools yet."
