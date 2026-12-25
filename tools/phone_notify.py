"""A notification on his phone, when he asks for one ('if you struggle, notify me')."""
from core import push
from core.tool_registry import tool, ToolError


@tool("notify_phone", "Send a notification to HIS OWN phone now. Use it when he asked to be told on his phone (when something is done, or when "
      "you are stuck). One short sentence; no passwords, addresses or other private details. Only say 'I sent it' after this "
      "tool says so.", {"message": {"type": "string", "description": "one short sentence for him"}})
def notify_phone(message):
    if not push.enabled():
        raise ToolError("Phone notifications are not set up. Tell him: Settings, Phone, turn on phone notifications.")
    if not push.send("Jarvis", message, priority=4):
        raise ToolError("The phone was NOT notified (no connection, or the same message was sent a moment ago). Tell him that.")
    return "The phone was notified."
