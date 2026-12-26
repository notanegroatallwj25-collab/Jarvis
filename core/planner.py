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
_CANT_TOOL = re.compile(r"(?i)\b(don'?t|do not) have (the |any |an? )?(necessary |right |direct |specific )?(tools?|ability|access)|"
                        r"(no|without) (the )?(tool|ability|access) to|(can'?t|cannot|unable to) (access|see|control|"
                        r"move|open|click|reach) (your|the) (screen|mouse|computer|pc|files?|apps?|browser|internet)|"
                        r"أداة[^.\n]{0,30}غير (?:متوفر|متاح)|(?:ليس لدي|ليست لدي|ما عندي|لا أملك|لا املك) (?:أي )?(?:أداة|اداة|القدرة|صلاحية)")
# "I will keep an eye out", "I'll let you know": true only when a watch, reminder or job was really made in this task
_LATER = re.compile(r"(?i)\b(?:i will|i'll|i am going to|i'm going to) (?:keep (?:an eye|watch|track|monitoring|checking)|watch (?:for|it|the|out)|monitor|(?:let you know|tell you|notify you|alert you|inform you|update you) (?:when|if|as soon|the moment|once|about any))\b|(?:سأ|سوف أ|راح أ|رح )(?:خبرك|راقب|تابع|علمك|نبهك|بلغك)")
_WATCH = re.compile(r"(?i)\b(?:let me know|tell me|notify me|alert me|inform me|warn me|ping me) (?:when(?:ever)?|if there(?:'s| is| are)|as soon as|once|the moment)\b|(?:خبرني|احكيلي|نبهني|بلغني|علمني|أخبرني|اخبرني) (?:لما|إذا|اذا|عندما|أول ما|اول ما|وقت ما)")


_KEEPS = re.compile(r"^(?:watch_|set_reminder|football_follow|save_workflow|start_background|make_project|change_project|minecraft_|chess_|run_workflow|delegate|mcp_|privacy_|set_prayer|football_settings)")
_ADMIT = re.compile(r"(?i)\b(couldn'?t|could not|can'?t|cannot|failed|unable|not able|didn'?t|did not|wasn'?t|"
                    r"was not|error|problem|unfortunately|sorry|instead)\b|لم |ما قدرت|فشل|للأسف|مع الأسف")
META = {"update_plan", "use_smarter_brain", "ask_user", "ask_permission", "recall", "recall_conversation",
        "recall_tasks", "list_memories", "memory_stats"}


_PROMISE = re.compile(r"(?i)\b(i will|i'll|let me|let's|i am going to|i'm going to)\s+(now\s+)?(go ahead and\s+)?"
                      r"(save|set|create|open|add|schedule|make|start|send|remember|keep|speak|talk|turn|play|"
                      r"search|look|check|get|book|remind|change|switch)\b|\bi can (?:certainly|definitely|absolutely|gladly|of course) (?!help|see|tell|explain|understand)[a-z]+\b|\bfrom now on\b|سأقوم|سوف أ(?=فتح|رسل|ضيف|حفظ|ذكر|شغل|بحث|ضبط|سجل|عمل|بدأ|حذف|نقل|ضغط|كتب|غير|شوف)|راح أ(?=فتح|رسل|ضيف|حفظ|ذكر|شغل|بحث|ضبط|سجل|عمل|بدأ|حذف|نقل|ضغط|كتب|غير|شوف)|رح أ(?=فتح|رسل|ضيف|حفظ|ذكر|شغل|بحث|ضبط|سجل|عمل|بدأ|حذف|نقل|ضغط|كتب|غير|شوف)|من الآن")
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


def _claimed(reply):
    """The first sentence part that says something was done. An honest "but I could not lock it" in the NEXT sentence does not excuse it
    (26 Dec: "I played the video. Then I tried to lock the PC, but I don't have a tool" - and no tool had run at all)."""
    for s in re.split(r"(?<=[.!?؟])[\"'”»]*\s+|\n+", reply or ""):
        m = _DID.search(s)
        if m and not _ADMIT.search(s) and not re.search(r"(?i)\b(?:yesterday|earlier|last (?:week|time|night)|days? ago)\b|امبارح|أمس", s):       # (what he did before, from his notes)
            return m.group(0)
    return ""


# what he says he did -> the tools that can have done it. "I could not play it. I've locked the computer": no lock tool had run (26 Dec)
_I = r"(?:\bi(?:'ve| have)?(?: also| just| now| already)? |\b(?:has|have) been |\b(?:is|are) now )"
_DEEDS = [(re.compile(p, re.I), re.compile(t)) for p, t in (
    (_I + r"locked\b(?=[^.]{0,20}\b(?:computer|pc|screen|laptop|it)\b)|(?:قفلت|تم قفل)", r"^lock_pc"),
    (_I + r"(?:set|added|created|scheduled)\b[^.]{0,25}\b(?:reminder|alarm|timer)|\breminder[^.]{0,40}\b(?:is|has been) (?:now )?set\b|سأذكرك|سوف أذكرك|راح أذكرك|رح ذكرك|بذكرك|تم (?:ضبط|إعداد|اضافة|إضافة) (?:ال)?(?:تذكير|منبه|مؤقت)|ضبطت (?:ال)?(?:تذكير|منبه)", r"^(?:set_reminder|save_workflow|add_event|watch_|football_|set_prayer|list_reminders|show_|minecraft_)"),
    (_I + r"(?:sent|emailed)\b(?=[^.]{0,30}\b(?:e-?mail|mail|message)\b)|(?:أرسلت|ارسلت|تم إرسال|تم ارسال)", r"^(?:send_email|notify_phone|prepare_|read_email|check_email|important_)"),
    (_I + r"(?:logged|recorded|noted|marked|ticked)\b|تم (?:تسجيل|تدوين)|(?:^|\s)(?:سجلت|دونت)\b", r"^(?:log_|habit|mark_prayer|goal|add_|complete_|remember|set_budget|write_|create_|update_memory|prayer_|money_|gym_)"),
    (_I + r"added\b(?=[^.]{0,60}\b(?:task|to-?do|list|calendar|notes?)\b)|تم(?:ت)? (?:إضافة|اضافة) (?:ال)?(?:مهمة|موعد|ملاحظة)|(?:أضفت|اضفت)", r"^(?:add_|set_reminder|watch_|remember|goal|habit|log_|create_|write_|save_|complete_|move_event)"),
    (_I + r"(?:deleted|removed|erased)\b|تم(?:ت)? (?:حذف|مسح|إزالة)|(?:^|\s)(?:حذفت|مسحت)\b", r"^(?:delete_|forget|undo_|organize|watch_remove|clear_|cancel_|disable_|complete_|move_|change_project|update_memory|run_python|write_|browser_|click|remove)"),
)]
_ANY_WAY = re.compile(r"^(?:run_powershell|screen_task|press_keys|click|use_control|browser_|delegate|run_workflow|mcp_|start_background|use_smarter|type_text|run_code|find_tools|test_new|instant)|_from_tool$")


def _no_such_deed(reply, real):
    """The first deed in the answer that no tool of this task can have done, or ''."""
    done = [n for n, ok in real if ok]
    if any(_ANY_WAY.search(n) for n in done):
        return ""
    for s in re.split(r"(?<=[.!?؟])\s+|\n+|(?<=,) (?:but|and) ", reply or ""):
        if re.search(r"(?i)\b(?:couldn'?t|could not|not|n't|if|would|before|earlier|yesterday|last (?:week|time)|previously)\b|لم |ما قدرت|لو |إذا|اذا|قبل|امبارح", s):
            continue
        for said, tools in _DEEDS:
            m = said.search(s)
            if m and not any(tools.search(n) for n in done):
                return s.strip()[:120]
    return ""


_AMOUNT = re.compile(r"(?i)(?:[$€£₪]\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s?(?:%|percent\b|dollars?\b|usd\b|euros?\b|eur\b|shekels?\b|ils\b|nis\b|dinars?\b|pounds?\b|gb\b|tb\b|mb\b|mah\b|"
                     r"km\b|kilomet\w+|kg\b|degrees?\b|people\b|users?\b|votes?\b|دولار|شيكل|يورو|دينار|بالمئة|درجة|كيلو))")
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def _value(s):
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _made_up_amount(text, reply, results, real):
    """A price, percentage or size in the answer that no result has. Sums, differences, products and rounding of known numbers are fine."""
    if any(n in ("calculate", "run_python", "think_deeply", "convert") for n, _ in real) or not any(results):
        return ""
    said = [(m.group(0).strip(), _value(m.group(1) or m.group(2))) for m in _AMOUNT.finditer(reply)]
    if not said:
        return ""
    known = {v for r in [*results, text or ""] for v in map(_value, _NUMBER.findall(str(r))) if v is not None}
    if not known:
        return ""                                      # nothing with numbers was looked up: then it is his own knowledge, marked or not
    few = sorted(known)[-60:]
    near = lambda a, b: abs(a - b) <= max(0.51 if min(abs(a), abs(b)) >= 10 else 0.051, abs(b) * 0.02)

    def explained(v):
        return any(near(v, k) for k in known) or any(near(v, x) for i, a in enumerate(few) for b in few[i:] for x in (a + b, abs(a - b), a * b, *( (a / b, b / a, a / b * 100, b / a * 100) if a and b else ()))) \
            or near(v, sum(few)) or near(v, sum(few) / len(few))
    odd = list(dict.fromkeys(w for w, v in said if v is not None and v >= 3 and not explained(v)))
    odd = [w for w in odd if not any(near(_value(_NUMBER.search(w).group(0)) , k * f) or near(_value(_NUMBER.search(w).group(0)), k / f) for k in known for f in (2, 3, 4, 5, 7, 10, 12, 24, 30, 52, 60, 100))]
    return "" if not odd else (f"{', '.join(odd[:4])} in your answer is in no tool result. Say only numbers a tool returned (or that you worked out from them), look it up, or leave it out. ")


_NOT_OVER = re.compile(r"(?i)\b(?:still (?:downloading|running|installing|loading|copying|uploading|building)|(?:download|installation|upload|copy|build) (?:has )?(?:started|is running|in progress)|not (?:finished|complete|done) yet|a download started)\b")
_OVER = re.compile(r"(?i)\b(?:(?:is|are|has been|have been|was) (?:now )?(?:downloaded|installed|uploaded|copied|finished|complete[d]?|built)|(?:i(?:'ve| have)? )(?:downloaded|installed|uploaded|copied|finished)|(?:download|installation|upload) (?:is |has )?(?:finished|complete[d]?|done))\b|تم (?:تنزيل|تثبيت|رفع)|نزلت|ثبتت")


def _unfinished(reply, results):
    """'Downloaded' while the last result says that it is still running."""
    if not results or not _OVER.search(reply) or not _NOT_OVER.search(str(results[-1])):
        return ""
    return (f"your answer says that it is finished (\"{_OVER.search(reply).group(0)}\"), but the last result says \"{_NOT_OVER.search(str(results[-1])).group(0)}\". "
            "Look whether it is complete now, or say that it is still running. ")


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
    claim = _claimed(reply)
    if not real and not past and claim and not _ASKS.search(reply or ""):
        return ("[Check before you finish: your answer says something was DONE (\"" + claim +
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
    wrong = _unfinished(reply, results) or (_made_up_amount(text, reply, results, real) if real else "")
    if wrong:
        return f"[Check before you finish: {wrong}{quiet0}]"
    deed = "" if past or busy or _ASKS.search(reply) else _no_such_deed(reply, real)
    if deed:
        return (f"[Check before you finish: you say \"{deed}\", but no tool of this task did that, so it did not happen. Do it now with the right tool, or say plainly that it is not done." + quiet0 + "]")
    if _WATCH.search(text or "") and not past and not busy and not _ASKS.search(reply) and not any(_KEEPS.search(n) or n in ("ask_user", "list_reminders") for n, _ in real):
        return ("[Check before you finish: he asked to be told when or if something happens. A look now is not enough. If it is something to keep watching (news, a price, a page, a match, a time), set it up now "
                "(watch_add, football_follow, set_reminder) and tell him in one sentence. If your answer already settles it, just give it again." + quiet0 + "]")
    later = _LATER.search(reply)
    if later and not busy and not any(ok and _KEEPS.search(n) for n, ok in real):
        return (f"[Check before you finish: you said \"{later.group(0)}\", but nothing was set up for that, so it will not happen. Do it now with the right tool (watch_add for news, prices and pages, "
                "set_reminder, football_follow...), or leave that promise out." + quiet0 + "]")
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
