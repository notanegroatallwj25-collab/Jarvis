"""Tools the brain uses to organise itself: a visible plan, escalation to the smarter model, task status."""
from core import tasks
from core.tool_registry import tool, ToolError


@tool("update_plan", "Write or update the plan for a multi-step task. Call it first for tasks with more than two "
      "steps, then again as steps finish or fail. The plan is shown to the user and saved, so the task can be resumed.",
      {"steps": {"type": "array", "description": "the whole plan, in order",
                 "items": {"type": "object", "properties": {
                     "step": {"type": "string", "description": "short description"},
                     "status": {"type": "string", "enum": ["todo", "doing", "done", "failed", "skipped"]},
                     "after": {"type": "array", "items": {"type": "integer"},
                               "description": "numbers of earlier steps this one needs (their result or effect)"}},
                     "required": ["step", "status"]}}})
def update_plan(steps):
    from core import planner
    clean = []
    for s in steps or []:
        if isinstance(s, str):
            s = {"step": s, "status": "todo"}
        st = s.get("status", "todo")
        after = []
        for d in s.get("after") or []:
            try:
                after.append(int(d))
            except (TypeError, ValueError):
                pass
        clean.append({"step": str(s.get("step", ""))[:200],
                      "status": st if st in ("todo", "doing", "done", "failed", "skipped") else "todo", "after": after})
    old = (tasks.current or {}).get("plan") or []
    same = [(s["step"], s["status"]) for s in old] == [(s["step"], s["status"]) for s in clean]
    if same and any(s["status"] == "failed" for s in clean):          # (NVIDIA NOCA refuses an unchanged plan after a failure; so do we)
        raise ToolError("this is the same plan as before, and a step of it failed. Change it: do the failed step in another way (other tool, other source), or mark it and "
                        "what depends on it as skipped and tell him why.")
    tasks.set_plan(clean)
    done = sum(1 for s in clean if s["status"] == "done")
    warn = planner.check_plan(clean)
    nxt = [i for i, s in enumerate(clean, 1) if s["status"] in ("todo", "doing")
           and all(clean[d - 1]["status"] == "done" for d in s["after"] if 0 < d <= len(clean))]
    return (f"Plan saved: {done} of {len(clean)} steps done."
            + (f" Ready to do now: step {', '.join(map(str, nxt[:3]))}." if nxt else "")
            + (" WARNING: " + " ".join(warn) if warn else ""))


@tool("read_result", "Read more of an earlier tool result of this conversation that was shortened. Only for results marked with read_result('r..').",
      {"name": {"type": "string", "description": "the name in the mark, e.g. r3"}, "page": {"type": "integer", "description": "which page (default 1)"},
       "find": {"type": "string", "description": "optional: only the part around these words"}}, required=["name"], untrusted=True)
def read_result(name, page=1, find=""):
    from core import results
    try:
        return results.read(name, page, find)
    except LookupError as e:
        raise ToolError(str(e))


@tool("find_tools", "You see only the tools that fit this request best; Jarvis has many more. When none of them can do what is needed, "
      "call this with what you need in English ('read a PDF', 'change screen brightness', 'send an email'): the matching tools are "
      "added and you can call them in your next step. Do this BEFORE saying that something is not possible.",
      {"need": {"type": "string", "description": "what the tool should do, in a few English words"}})
def find_tools(need):
    from core import brain
    found = brain.tools_for(need, 8)
    return "Added, call them now: " + " | ".join(f"{t['function']['name']}: {t['function']['description'][:140]}" for t in found) if found \
        else "No tool fits. Write one with test_new_tool, or use run_python, the browser or the screen."


@tool("use_smarter_brain", "Hand the rest of this task to the strongest available model. Use it when the task needs "
      "careful planning, deep reasoning, research, coding, or when you are failing or unsure.")
def use_smarter_brain():
    return "Switching to the smarter brain."      # the brain loop handles the actual switch
