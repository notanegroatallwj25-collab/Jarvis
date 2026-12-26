"""Lets Jarvis ask you a question when he needs more information."""
from core import voice
from core.tool_registry import tool

SILENT = (
        "He did not answer. Do not stop because of that: when the most likely meaning is harmless and can be undone, go on with it and tell him what you assumed. "
        "For anything that sends, buys, deletes or cannot be undone: leave that part, finish the others, and say what you still need from him.")


@tool("ask_user", "Ask the user a question out loud and get his spoken answer. Use when a detail is missing or unclear.",
      {"question": {"type": "string", "description": "the question to ask"}})
def ask_user(question):
    answer = voice.ask(question, 12)               # spoken or typed
    print("YOU:", answer or "(nothing heard)")
    return f"He answered: {answer}" if answer else SILENT
