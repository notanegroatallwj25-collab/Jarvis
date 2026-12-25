"""Website monitor tools: watch a page, a price, news on a topic, or words on a page; list, check, pause, remove."""
from core import watcher
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
N = lambda d: {"type": "number", "description": d}
I = lambda d: {"type": "integer", "description": d}
B = lambda d: {"type": "boolean", "description": d}


@tool("watch_add", "Start WATCHING something on the internet and tell him when it changes in an important way: a "
      "product price (kind price, with below=his limit), news on a topic (kind news, query=the topic, no address "
      "needed), a page (kind page), or words appearing/disappearing on a page (kind text, e.g. 'in stock', or "
      "'sold out' with when=disappears). Checks it once now to be sure it works.",
      {"kind": S("price, news, page or text (guessed when left out)"), "url": S("the web address (not for news topics)"),
       "query": S("news: the topic, e.g. 'Barcelona transfer' or 'Palestine weather warning'"),
       "name": S("a short name for it"), "below": N("price: tell him when it is at or below this"),
       "above": N("price: tell him when it is at or above this"),
       "drop_percent": N("price: tell him when it drops by at least this many percent (default 1)"),
       "keywords": S("words, comma separated: for text the words to look for, for news/page only lines with them"),
       "when": S("text: appears (default) or disappears"), "selector": S("only this part of the page (CSS selector)"),
       "every": I("check every N minutes (at least 15, default 60)"),
       "near": N("price: roughly what the price is now, when the page shows several prices")})
def watch_add(kind="", url="", query="", name="", below=None, above=None, drop_percent=None, keywords="",
              when="appears", selector="", every=60, near=None):
    try:
        r = watcher.add(name, kind, url, query, selector, keywords, below, above, drop_percent, when, every, near)
    except ValueError as e:
        raise ToolError(str(e))
    watcher.check(r)
    r = watcher.find(r["id"])
    st = r["state"]
    if not st.get("ok"):
        watcher.remove(r["id"])
        raise ToolError(f"I could not read it, so I did not add the watch: {st.get('error')}")
    extra = ""
    if r["kind"] == "price":
        extra = f" The price now is {st.get('value')} (from the {st.get('how')})."
    elif r["kind"] == "news":
        extra = f" Latest headline now: {st.get('value')}. I will tell you about NEW ones."
    elif r["kind"] == "text":
        extra = f" Right now: {st.get('value')}."
    return f"Watching #{r['id']} {r['name']}, every {r['every']} minutes.{extra}"


@tool("watch_list", "List what he is watching on the internet (monitor): current value, last check, problems.", {})
def watch_list():
    rs = watcher.rules()
    if not rs:
        return "You are not watching anything yet."
    return "\n".join(watcher.describe(r) for r in rs)


@tool("watch_check", "Check watched pages / prices / news NOW instead of waiting (one by name or number, or all).",
      {"watch": S("its name or number; empty = all")}, untrusted=True)
def watch_check(watch=""):
    targets = [watcher.find(watch)] if watch else watcher.rules()
    if watch and not targets[0]:
        raise ToolError(f"Nothing watched is called '{watch}'.")
    out = []
    for r in targets:
        notes = watcher.check(r)
        r = watcher.find(r["id"])
        out.append(watcher.describe(r) + ("\n   NEW: " + " ".join(notes) if notes else "\n   no important change"))
    return "\n".join(out) if out else "You are not watching anything yet."


@tool("watch_pause", "Pause or resume one watch.", {"watch": S("its name or number"), "on": B("true = resume")},
      required=["watch"])
def watch_pause(watch, on=False):
    r = watcher.find(watch)
    if not r:
        raise ToolError(f"Nothing watched is called '{watch}'.")
    watcher.set_enabled(r["id"], on)
    return f"{'Resumed' if on else 'Paused'} #{r['id']} {r['name']}."


@tool("watch_remove", "Stop watching something and delete that watch.", {"watch": S("its name or number")},
      risk=CONFIRM, required=["watch"])
def watch_remove(watch):
    r = watcher.find(watch)
    if not r:
        raise ToolError(f"Nothing watched is called '{watch}'.")
    watcher.remove(r["id"])
    return f"Stopped watching #{r['id']} {r['name']}."
