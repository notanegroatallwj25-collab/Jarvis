"""Jarvis's own window: show it, hide it, open one of its pages (Chat, Activity, System...). Direct, no screen clicks."""
from core import events
from core.tool_registry import tool, ToolError

PAGES = ["Chat", "Plan & Jobs", "Activity", "Memory", "Files", "System", "Prayer", "Football", "Life", "Monitor",
         "Tools & Plugins", "Brains", "Settings"]


def _quick(a, result, lang):
    if result.startswith("Error") or "There is no page" in result:
        return None
    if a.get("action") == "page":
        return f"صفحة {a.get('page')} مفتوحة." if lang == "ar" else f"The {a.get('page', '').title()} page is open, sir."
    return None


@tool("jarvis_window", "Control YOUR OWN Jarvis window directly (never click on it for this): show it, hide it, or "
      "open one of its pages: " + ", ".join(PAGES) + ". 'open the activity tab', 'go back to chat', 'show me your "
      "settings', 'hide your window'.",
      {"action": {"type": "string", "enum": ["show", "hide", "page"]},
       "page": {"type": "string", "description": "for action=page: the page name, e.g. Chat or Activity"}},
      required=["action"], quick=_quick)
def jarvis_window(action, page=""):
    if not events.gui_window:
        raise ToolError("The Jarvis window is not open (he started Jarvis without it).")
    if action == "page" and not page:
        raise ToolError("Say which page: " + ", ".join(PAGES))
    r = events.gui_window(action, page)
    if r.startswith("Error") or r.startswith("There is no page"):
        raise ToolError(r)
    return r
