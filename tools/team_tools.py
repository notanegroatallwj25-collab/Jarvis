"""The team of specialists (core/agents.py) and what he learned from his mistakes (core/lessons.py)."""
from core import agents
from core import lessons as book
from core.permissions import CONFIRM
from core import tool_registry as registry
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}


@tool("delegate", "Split a BIG request between specialists; pieces that only look things up run at the same time. Use it when there are two or more separate, larger pieces, like researching "
      "several things and then writing a document or table about them. Not for one question, one app or quick commands: do those yourself. Specialists: "
      "researcher (web facts), analyst (numbers, reasoning), files (find, read, move), writer (Word, Excel, PowerPoint, texts), secretary (calendar, to-do, notes, email), operator (apps, browser, screen). "
      "You get their reports, each checked against what its tools really did.",
      {"tasks": {"type": "array", "description": "the pieces, in order", "items": {"type": "object", "properties": {
          "agent": {"type": "string", "enum": list(agents.ROSTER)},
          "goal": S("everything the specialist must know: he cannot see the conversation"),
          "after": {"type": "array", "items": {"type": "integer"}, "description": "numbers of earlier pieces whose result it needs"}}, "required": ["agent", "goal"]}}})
def delegate(tasks):
    try:
        return agents.summary(agents.run(tasks, getattr(registry.running, "cancel", None), background=getattr(registry.running, "background", False)))
    except ValueError as e:
        raise ToolError(str(e))


@tool("lessons", "What you learned from your own mistakes in earlier tasks: show it, or forget one (number) or all of it.",
      {"action": {"type": "string", "enum": ["list", "forget", "forget_all"]}, "number": {"type": "integer", "description": "which one to forget"}},
      required=["action"], risk=CONFIRM, describe=lambda a: {"list": "show what I learned from mistakes", "forget": f"forget lesson {a.get('number')}"}.get(a.get("action"), "forget everything I learned from mistakes"))
def lessons(action="list", number=None):
    if action == "list":
        rows = book.listing()
        return "\n".join(f"#{r['id']} \"{r['request'][:80]}\": {r['text'][:220]}" for r in rows) or "Nothing learned yet: no task went wrong in a way that teaches something."
    if action == "forget" and not number:
        raise ToolError("which number? (list shows them)")
    n = book.forget(number if action == "forget" else None)
    return f"Forgotten: {n}." if n else "There was nothing to forget."
