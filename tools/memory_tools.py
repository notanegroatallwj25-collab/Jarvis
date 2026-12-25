"""Memory tools: remember, recall (by meaning), list, update, forget, earlier conversations and tasks.
Saving a fact through the brain needs your approval; clear statements about yourself are learned automatically
(memory.auto_learn in config.yaml)."""
from core import memory
from core.permissions import CONFIRM, DANGEROUS
from core.tool_registry import tool

S = lambda d: {"type": "string", "description": d}
N = {"type": "number"}
CATS = ["health", "personal", "preference", "work", "hobby", "device", "routine", "other"]


def _line(f):
    return f"#{f['id']} [{f.get('category') or 'other'}, importance {f.get('importance') or 2}]: {f['text']}"


@tool("remember", "Save a lasting fact or preference about the user to long-term memory.",
      {"fact": S("one clear sentence, e.g. 'He prefers dark mode'"),
       "category": {"type": "string", "enum": CATS, "description": "leave out to choose automatically"},
       "importance": {"type": "integer", "description": "1-5, leave out to choose automatically"}},
      required=["fact"], risk=CONFIRM, describe=lambda a: f"remember this: {a.get('fact')}")
def remember(fact, category=None, importance=None):
    try:
        fid = memory.add_fact(fact, category, importance)
    except ValueError as e:
        return str(e)
    f = next((x for x in memory.list_facts(500) if x["id"] == fid), None)
    return f"Saved as memory {_line(f)}." if f else f"Saved as memory number {fid}."


@tool("recall", "Search long-term memory by MEANING for facts about the user (e.g. 'what computer does he prefer' "
      "finds 'likes gaming laptops').", {"query": S("what to look for, in plain words")})
def recall(query):
    found = memory.search_facts(query, 6)
    return "\n".join(_line(f) for f in found) if found else "Nothing in memory about that."


@tool("list_memories", "List what is stored in long-term memory about the user, most important first.",
      {"category": {"type": "string", "enum": CATS, "description": "only this kind; leave out for all"}}, required=[])
def list_memories(category=None):
    facts = memory.list_facts(60, category)
    return "\n".join(_line(f) for f in facts) if facts else "Memory is empty."


@tool("update_memory", "Change the text (and optionally the category or importance) of a stored memory.",
      {"memory_id": N, "new_text": S("corrected fact"), "category": {"type": "string", "enum": CATS},
       "importance": {"type": "integer", "description": "1-5"}}, required=["memory_id", "new_text"], risk=CONFIRM,
      describe=lambda a: f"change memory number {a.get('memory_id')} to: {a.get('new_text')}")
def update_memory(memory_id, new_text, category=None, importance=None):
    try:
        return "Memory updated." if memory.update_fact(memory_id, new_text, category, importance) else "No memory with that number."
    except ValueError as e:
        return str(e)


@tool("forget", "Delete one stored memory by its number (use recall or list_memories to find the number).",
      {"memory_id": N}, risk=CONFIRM, describe=lambda a: f"forget memory number {a.get('memory_id')}")
def forget(memory_id):
    return "Memory deleted." if memory.delete_fact(memory_id) else "No memory with that number."


@tool("recall_conversation", "Search everything the user said in earlier conversations, by meaning "
      "(e.g. 'what did I say about my exam').", {"query": S("what it was about")}, untrusted=True)
def recall_conversation(query):
    found = memory.search_messages(query, 6, skip_recent=0, minimum=0.35)
    return "\n".join(f"{m['ts'][:16]}: \"{m['text'][:300]}\"" for m in found) if found else "I found nothing he said about that."


@tool("recall_tasks", "Search earlier tasks Jarvis did for the user, by meaning.", {"query": S("what the task was about")})
def recall_tasks(query):
    tasks = memory.search_tasks(query, 5, minimum=0.35)
    if not tasks:
        return "No earlier task found about that."
    return " | ".join(f"{t['ts']}: asked '{t['request']}' -> {(t['result'] or '')[:120]} (tools: {t['tools']})" for t in tasks)


@tool("memory_stats", "How much Jarvis remembers and whether meaning search is working.", required=[])
def memory_stats():
    s = memory.stats()
    return (f"Facts: {s['facts']['count']}, earlier messages: {s['messages']['count']}, earlier tasks: "
            f"{s['tasks']['count']}. Searchable by meaning: {s['facts']['searchable'] + s['messages']['searchable'] + s['tasks']['searchable']} "
            f"items. Search model: {s['model']}.")


@tool("clear_conversation_history", "Delete all saved conversation history (facts are kept).", risk=DANGEROUS,
      describe=lambda a: "delete all saved conversation history")
def clear_conversation_history():
    return f"Deleted {memory.clear_conversations()} saved messages."
