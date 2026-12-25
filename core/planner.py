"""Understanding requests with several parts, plans whose steps depend on each other, and a last check before
Jarvis says a task is done.

split(text)          "open notepad and type hello in it, then remind me at 5" ->
                     [{n:1, text:"open notepad"}, {n:2, text:"type hello in it", after:[1]}, {n:3, ...}]
                     English and Arabic. Only splits where a new command starts, so "salt and pepper" stays one part.
request_note(text)   the hint given to the brain for a request with several parts.
check_plan(steps)    problems in a plan: a step done before the step it needs, steps blocked by a failed one.
final_check(...)     before the final answer: steps of the plan still open, fewer actions than commands, or a
                     success claim right after a failed action. The brain gets ONE note and must fix or explain it.
reference_hint(...)  'delete the second one', 'what about their prices': points the brain at what was just shown."""
import re

VERB_EN = (r"open|close|quit|exit|play|pause|resume|stop|start|launch|run|set|remind|add|create|make|write|send|email|"
           r"message|search|find|look|google|check|show|tell|read|turn|mute|unmute|lock|delete|remove|move|copy|"
           r"rename|organi[sz]e|tidy|clean|download|save|schedule|book|put|call|text|take|go|navigate|join|mark|"
           r"translate|summari[sz]e|switch|minimi[sz]e|maximi[sz]e|shut|shutdown|restart|empty|clear|give|get|list|"
           r"draw|type|click|install|update|record|scan|compare|research|explain|calculate|convert|increase|decrease|"
           r"raise|lower|change|tick|complete|finish|cancel|pin|show|watch|listen|buy|order|reply|answer|prepare")
VERB_AR = (r"افتح|سكر|اغلق|أغلق|شغل|شغّل|وقف|أوقف|ابحث|دور|ذكرني|أضف|اضف|ضيف|اكتب|ارسل|أرسل|اعرض|قل|قلي|"
           r"احكيلي|خبرني|اخبرني|شوف|نظم|رتب|احذف|امسح|انقل|خلي|حط|سجل|ترجم|لخص|ضع|اعمل|سوي|جهز|حضر|افحص|علي|"
           r"نزل|خفض|غير|اتصل|العب|العب|صور|اطفي|أطفئ|طفي")
_LEAD = r"(?:(?:please|also|then|and|jarvis|now|plus|can you|could you)\s+)*"
_SEP = re.compile(
    rf"(?i)\s*(?:[.;!?؟]\s+|,?\s+and then\s+|,?\s+then\s+|,?\s+after that,?\s+|,?\s+afterwards,?\s+|,?\s+and also\s+|"
    rf",\s+(?={_LEAD}(?:{VERB_EN})\b)|\s+(?:and|also|plus)\s+(?={_LEAD}(?:{VERB_EN})\b)|"
    rf"\s*،\s*|\s+(?:ثم|وبعدين|بعدين|وبعدها|بعدها|وكمان|كمان)\s+|\s+و(?=(?:{VERB_AR})))")
_USES = re.compile(r"(?i)\b(it|them|that|those|this|these|there|its|their|"
                    r"the results?|the file|the document|the video|the page|the link|the answer|the list|what you found)"
                    r"\b|فيه|فيها|منه|منها|عليه|عليها|هاد|هذا|هذه|النتيجة|النتائج")
_THEN_AR = re.compile(r"(?:ثم|بعدين|وبعدين|بعدها|وبعدها)\s*$")
_IS_CMD = re.compile(rf"(?i)^{_LEAD}(?:{VERB_EN})\b|^(?:{VERB_AR})|^(?:remind|what|when|how|is|are|do)\b")


def split(text):
    """The separate commands in one sentence, with which earlier part each one needs."""
    text = (text or "").strip()
    if not text:
        return []
    pieces, last, seps = [], 0, []
    for m in _SEP.finditer(text):
        piece = text[last:m.start()].strip(" ,،")
        if piece:
            pieces.append(piece)
            seps.append(m.group(0))
        last = m.end()
    tail = text[last:].strip(" ,،.?!")
    if tail:
        pieces.append(tail)
    parts = []
    for i, p in enumerate(pieces):
        sep = seps[i - 1] if i else ""
        if parts and len(p.split()) < 2 and not _IS_CMD.search(p):
            parts[-1]["text"] += " " + sep.strip() + " " + p         # 'and stuff', 'too': not a new command
            continue
        part = {"n": len(parts) + 1, "text": p, "after": [], "uses": []}
        if parts and _USES.search(p):
            part["uses"] = [parts[-1]["n"]]                          # needs the earlier part's result
        if parts and (part["uses"] or re.search(r"(?i)then|after|بعد|ثم", sep)):
            part["after"] = [parts[-1]["n"]]                         # comes after it (order only, unless 'uses')
        parts.append(part)
    return parts


_INFO = re.compile(r"(?i)^(?:please\s+)?(tell|show|say|let me know|what|when|where|how|is|are|do|explain)\b|^(قل|قلي|احكيلي|خبرني|شو|متى|وين|كيف)")


def commands(text):
    """How many of the parts are commands (things to do), not chat."""
    return sum(1 for p in split(text) if _IS_CMD.search(p["text"]))


def actions_wanted(text):
    """Parts that need an ACTION (not 'tell me where it is', which is just the answer)."""
    return sum(1 for p in split(text) if _IS_CMD.search(p["text"]) and not _INFO.search(p["text"]))


def request_note(text):
    parts = split(text)
    if len(parts) < 2:
        return ""
    def dep(p):
        if p["uses"]:
            return f" (uses the result of {', '.join(map(str, p['uses']))})"
        return f" (after {', '.join(map(str, p['after']))})" if p["after"] else ""
    items = "; ".join(f"{p['n']}) {p['text']}{dep(p)}" for p in parts)
    return (f" [This request has {len(parts)} parts: {items}. Do every part, in that order. 'after' is only the order: "
            "do that part even if the earlier one failed. Only a part that 'uses the result' of a failed part cannot be "
            "done. In the answer, say in a few words what happened with each part, and clearly which one failed and why. Talk naturally: never say 'part 1' or 'part 2'.]")


# ---------------------------------------------------------------- plans
def check_plan(steps):
    """Warnings for a plan: [{'step', 'status', 'after': [numbers]}]."""
    out = []
    status = {i: s.get("status", "todo") for i, s in enumerate(steps, 1)}
    for i, s in enumerate(steps, 1):
        for d in s.get("after") or []:
            if not isinstance(d, int) or d < 1 or d >= i:
                out.append(f"Step {i} says it needs step {d}, which is not an earlier step: fix the plan.")
                continue
            if status[i] in ("doing", "done") and status[d] in ("todo", "doing"):
                out.append(f"Step {i} needs step {d}, which is not finished yet. Do step {d} first.")
            if status[d] in ("failed", "skipped") and status[i] in ("todo", "doing"):
                out.append(f"Step {i} needs step {d}, which {status[d]}. Either do step {d} another way (different tool "
                           f"or approach), or mark step {i} skipped and tell him why.")
    return out


def open_steps(steps):
    return [i for i, s in enumerate(steps or [], 1) if s.get("status") in ("todo", "doing")]


# ---------------------------------------------------------------- the last check before "done"
_CLAIM = re.compile(r"(?i)\b(done|opened|played|playing|sent|created|saved|set|added|deleted|moved|finished|"
                    r"completed|started|turned|scheduled|booked|it'?s (now )?(open|on|playing|ready))\b|تم|فتحت|شغلت|"
                    r"أرسلت|ارسلت|حفظت|أضفت|اضفت")
# "I marked Dhuhr as prayed" / "لقد سجلت صلاة العصر" with no tool run = nothing happened (seen in real use)
_DID = re.compile(r"(?i)\b(i(?:'ve| have)? (?:just )?(?:marked|logged|recorded|ticked|added|saved|set|scheduled|opened|"
                  r"started|played|sent|created|deleted|moved|turned|booked|noted|written|wrote|put|looked (?:it |them |this |that )?up|searched|researched|compared|prepared|drafted|generated|downloaded|built)|"
                  r"(?:has|have) been (?:marked|logged|recorded|ticked|added|saved|set|scheduled|sent|created|deleted)|"
                  r"is (?:now )?(?:marked|logged|saved|set|playing|open)\b)|"
                  r"(?:لقد |قد )?(?:سجلت|حفظت|أضفت|اضفت|فتحت|شغلت|أرسلت|ارسلت|ضبطت|حذفت|نقلت|علّمت|علمت)")
_ASKS = re.compile(r"(?i)\b(shall i|should i|do you want me to|would you like me to|want me to)\b|هل تريد|بدك")
_CANT_TOOL = re.compile(r"(?i)\b(don'?t|do not) have (the |any )?(necessary |right )?(tools?|ability|access)|"
                        r"(no|without) (the )?(tool|ability|access) to|(can'?t|cannot|unable to) (access|see|control|"
                        r"move|open|click|reach) (your|the) (screen|mouse|computer|pc|files?|apps?|browser|internet)")
_ADMIT = re.compile(r"(?i)\b(couldn'?t|could not|can'?t|cannot|failed|unable|not able|didn'?t|did not|wasn'?t|"
                    r"was not|error|problem|unfortunately|sorry|instead)\b|لم |ما قدرت|فشل|للأسف|مع الأسف")
META = {"update_plan", "use_smarter_brain", "ask_user", "ask_permission", "recall", "recall_conversation",
        "recall_tasks", "list_memories", "memory_stats"}


_PROMISE = re.compile(r"(?i)\b(i will|i'll|let me|let's|i am going to|i'm going to)\s+(now\s+)?(go ahead and\s+)?"
                      r"(save|set|create|open|add|schedule|make|start|send|remember|keep|speak|talk|turn|play|"
                      r"search|look|check|get|book|remind|change|switch)\b|\bfrom now on\b|سأقوم|سوف أ(?=فتح|رسل|ضيف|حفظ|ذكر|شغل|بحث|ضبط|سجل|عمل|بدأ|حذف|نقل|ضغط|كتب|غير|شوف)|راح أ(?=فتح|رسل|ضيف|حفظ|ذكر|شغل|بحث|ضبط|سجل|عمل|بدأ|حذف|نقل|ضغط|كتب|غير|شوف)|رح أ(?=فتح|رسل|ضيف|حفظ|ذكر|شغل|بحث|ضبط|سجل|عمل|بدأ|حذف|نقل|ضغط|كتب|غير|شوف)|من الآن")
# "I'm keeping an eye on the board", "I'm still building it": only true when something really runs
_ONGOING = re.compile(r"(?i)\bi(?:'m| am) (?:still |now |already |currently |just )*(?:keeping (?:an eye|track|watch)|watching (?:the|your|for|this|it)|monitoring|scanning|building|making (?:the|your|it|a)|creating|generating|"
                      r"working on (?:it|the|your|that)|writing the code|putting the finishing)\b|\bi'?ve already (?:scanned|checked|looked at)\b|(?:عم|قاعد) (?:راقب|براقب|ببني|بعمل|بشتغل)")
_TIME = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b|"
                   # '5.30' is a time only with am/pm or after 'at' (else it is money or a decimal: 0.05 dollars)
                   r"(?:(?<=\bat )|(?<=\bat\s\s))([01]?\d|2[0-3])\.([0-5]\d)\b|\b([01]?\d|2[0-3])\.([0-5]\d)(?=\s?[ap]\.?m\b)", re.I)


def _times(s, loose=False):
    out = set()
    for g in _TIME.findall(s or ""):
        h, m = next((g[i], g[i + 1]) for i in (0, 2, 4) if g[i])
        out.add((int(h), int(m)))
    if loose:                                   # what he said: "at 9", "9 am", "half past 5"
        for h in re.findall(r"\b([01]?\d|2[0-3])\b(?![:.]\d)", s or ""):
            out.add((int(h), 0)); out.add((int(h), 30))
    return out


# tools that only find things out or think (no action on the PC): a plan is not needed for them
THINKING = {"research", "fact_check", "think_deeply", "calculate", "run_python", "search_web", "read_webpage", "recall",
            "recall_conversation", "recall_tasks", "get_datetime", "read_file", "read_document", "look_at_screen",
            "read_screen_text"}


_DONE = r"(?:open|start|launch|do|say|stop|click|press|delete|play|send|clos|turn|set|sett|search|typ|chang)(?:ed|e|ing|t)?"
# "why did you open the launcher?", "why when I told you ..., you opened ...": about HIS OWN earlier action, not a new job
ABOUT_BEFORE = re.compile(r"(?i)\b(?:why|how come)\b.{0,80}\b(?:did(?:n'?t)? (?:you|u)|(?:you|u|yo) " + _DONE + r"|(?:you|u) (?:did|said|sent))\b|\bwhat did (?:you|u) (?:do|just|say|open|click)\b|"
                          r"\b(?:you|u) (?:" + _DONE + r"|did|said|sent)\b.{0,60}\bwhy\b|(?:ليش|لماذا|ليه)\s.{0,40}(?:فتحت|شغلت|حكيت|عملت|سكرت|حذفت|وقفت|كبست)")


def final_check(text, reply, actions, plan=None, results=(), now=None, busy=True):
    """actions: [(tool name, ok)] done in this task, results: the tool result texts. Returns a note for the brain,
    or '' when all is fine. busy: something of his really runs in the background."""
    import datetime as _dt
    actions = [a[:2] for a in actions]
    reply = (reply or "").replace("\u2019", "'")         # some models write a curly apostrophe: it hid the promise "I'll send you ..."
    real = [(n, ok) for n, ok in actions if n not in META]
    quiet0 = " Never mention this check to him: just answer."
    from core import situation                            # (also "what did you use to build it?")
    past = bool(ABOUT_BEFORE.search(text or "")) or situation.about_own_work(text)         # "why did you open the launcher?" wants a reason, not the launcher again (24 Dec)
    if not real and not past and _DID.search(reply or "") and not _ADMIT.search(reply or "") and not _ASKS.search(reply or ""):
        return ("[Check before you finish: your answer says something was DONE (\"" + _DID.search(reply).group(0) +
                "\"), but no tool ran in this task, so nothing happened. Do it now with the right tool (mark_prayer, "
                "habit, log_money, complete_task, set_reminder, open_app...), or, if you only meant advice, say it "
                "without claiming an action." + quiet0 + "]")
    if not busy and _ONGOING.search(reply) and not _ASKS.search(reply) and not any(ok for _, ok in real):
        return ("[Check before you finish: you said \"" + _ONGOING.search(reply).group(0) + "\", but nothing is running and no tool did that. Start it now with the right tool if he "
                "wants it, or say plainly that it is not running." + quiet0 + "]")
    if not real and _CANT_TOOL.search(reply or ""):
        return ("[Check before you finish: you said you cannot do this or have no tool for it, but you did not try. "
                "You have tools for almost everything on this PC (screen, mouse, files, apps, browser, web research, "
                "calendar, tasks, notes, prayer, money, gym, habits, reminders, email, YouTube, chess...). Pick the "
                "right one and do it; only if none fits, say so plainly." + quiet0 + "]")
    if not any(ok for _, ok in real) and _PROMISE.search(reply or "") and not _ADMIT.search(reply or ""):
        return ("[Check before you finish: you said you will do something (\"" + _PROMISE.search(reply).group(0) +
                "\"), but no tool did it, so nothing happened and it will be forgotten. Do it now with the right tool "
                "(voice_settings for how you talk, save_workflow for something every day, set_reminder, remember...), "
                "or say plainly that you cannot." + quiet0 + "]")
    if real and results and not any(n in ("look_at_screen", "screen_task") or n.startswith("click") for n, _ in real):      # (a time he SAW is in a picture, not in a text)
        said = _times(reply)
        known = set().union(*[_times(r) for r in results], _times(text, loose=True))
        n = now or _dt.datetime.now()
        for d in range(-3, 4):
            t = n + _dt.timedelta(minutes=d)
            known.add((t.hour, t.minute))
        made_up = [f"{h}:{m:02d}" for h, m in said if (h, m) not in known and ((h + 12) % 24, m) not in known
                   and (h - 12, m) not in known]
        if made_up:
            return (f"[Check before you finish: the time(s) {', '.join(made_up)} in your answer are not in any tool "
                    "result. Never invent times (prayer times, kick-offs, appointments): use only what a tool returned, "
                    "or call the right tool (e.g. prayer_times for a prayer's time)." + quiet0 + "]")
    left = open_steps(plan)
    succeeded = sum(1 for _, ok in real if ok)
    if real and all(n in THINKING for n, _ in real):
        left = []                 # a question answered by thinking / looking things up: an unticked plan does not matter
    quiet = " Never mention this check or the plan to him: just answer."
    # a plan not ticked off after enough actions is just untidy; one step of slack for "tell him the result"
    if len(left) >= 2 and real and succeeded < len(plan or []) - 1:
        return (f"[Check before you finish: plan step(s) {', '.join(map(str, left))} are not marked done. If something "
                "HE ASKED FOR is not done yet, do it now; steps he did not ask for are not needed (a preview means "
                "only the preview). Then give him your complete answer with the results, as if it were your first "
                "answer." + quiet + "]")
    last_result = str(results[-1]) if results else ""
    if real and real[-1][1] and _CLAIM.search(reply or "") and not _ADMIT.search(reply or "") and \
            re.search(r"(?i)nothing (on it |visible |on screen )?changed|NOTHING on it changed", last_result):
        return ("[Check before you finish: your last action reported that NOTHING changed, so it may not have worked, "
                "but your answer says it did. Look first (look_at_screen or browser_read) and then say what is really "
                "on screen; if it did not work, try another way or tell him." + quiet + "]")
    if real and not real[-1][1] and _CLAIM.search(reply or "") and not _ADMIT.search(reply or ""):
        return ("[Check before you finish: your last action FAILED, but your answer sounds like it worked. Do not claim "
                "success: try another way, or tell him plainly what did not work." + quiet + "]")
    want = actions_wanted(text)
    if want >= 2 and real and len({n for n, _ in real}) < want and not _ADMIT.search(reply or ""):
        parts = "; ".join(f"{p['n']}) {p['text']}" for p in split(text))
        return (f"[Check before you finish: he asked for {want} things ({parts}) but you used only "
                f"{len({n for n, _ in real})} kind(s) of action. If a part is not done yet, do it now. If everything is "
                "really done, give him your complete answer again (with the results), naming each part." + quiet + "]")
    return ""


# ---------------------------------------------------------------- 'the second one', 'their prices'
_REF = re.compile(r"(?i)\b(it|its|them|their|they|those|these|that one|this one|the (first|second|third|last|other|"
                  r"next|previous|same) (one|ones)?|one of them|the one|both|all of them|which one)\b|"
                  r"الأول|الاول|الثاني|التاني|الأخير|الاخير|هاد|هذا|هذه|هدول|كلهم|منهم|حقهم|تبعهم")


def reference_hint(text, history):
    """If the request points at something earlier ('delete the second one'), say where it most likely is."""
    if not _REF.search(text or "") or not history:
        return ""
    for m in reversed(history):
        if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
            last = m["content"].strip()
            return (" [He refers to something earlier ('" + _REF.search(text).group(0) + "'): most likely in your "
                    f"previous answer or its actions: \"{last[:400]}\". Use that; ask only if it is really unclear.]")
    return ""
