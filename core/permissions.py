"""The ONE gate every tool passes through. The AI cannot skip this.
SAFE runs at once. CONFIRM asks you (voice 'yes' or the GUI Approve button).
DANGEROUS shows exactly what will happen and needs 'yes confirm' (or the GUI Approve button).
You answer by voice or with the GUI buttons."""
import os, re, threading, time
from core import config, events, voice
from core.logger import log_action

SAFE, CONFIRM, DANGEROUS = "SAFE", "CONFIRM", "DANGEROUS"
LEVEL = {SAFE: 0, CONFIRM: 1, DANGEROUS: 2}
YES = re.compile(r"\b(yes|yeah|yea|yep|yup|ya|sure|okay|ok|alright|all right|fine|of course|go ahead|go on|do it|"
                 r"please do|allow\w*|approv\w*|permi\w*|granted|you can|you may|correct|absolutely|definitely|"
                 r"نعم|اي|أيوه|ايوه|ايوا|اه|آه|تمام|موافق|طيب|اكيد|أكيد|مسموح|اسمحلك|بسمحلك|يلا|ماشي|اوكي|اوك)\b")
NO = re.compile(r"\b(no|nope|nah|don't|do not|deny|denied|cancel|stop|never|not now|لا|لأ|كلا|ما بدي|ممنوع)\b")
FIRM_NO = re.compile(r"\b(not allowed|don't|do not|never|deny|denied|no no|not now|مش مسموح|ممنوع|لا تعمل|ما بدي)\b")


# 'yes' phrases that contain a no-word ("don't worry, go ahead", "I don't mind", "no problem")
YES_IDIOM = re.compile(r"\b(go for it|no problem|no worries|don'?t worry|do not worry|i don'?t mind|i do not mind|"
                       r"not a problem|by all means|sure thing)\b|(?<!\w)يس(?!\w)|ولا يهمك|عادي|ما في مشكلة|مافي مشكلة")


def understand_answer(text):
    """True (yes), False (no) or None (not clear) for a spoken answer to a CONFIRM question."""
    low = (text or "").lower()
    if YES_IDIOM.search(low):
        rest = YES_IDIOM.sub(" ", low)
        if not FIRM_NO.search(rest) and not NO.search(rest):
            return True
        low = rest
    if FIRM_NO.search(low):
        return False
    yes, no = bool(YES.search(low)), bool(NO.search(low))
    if yes and not no:
        return True
    if no and not yes:
        return False
    return None


STRONG_YES = re.compile(r"\b(confirm|confirmed|أكد|اكد|تأكيد|أؤكد|اؤكد)\b")
GROUPS = {"hf_create": "make files with free online AI apps (pictures, music, video, 3D)",
          "screen": "control your mouse and keyboard", "browser": "click and type in the automation browser",
          "code": "run Python code in the sandbox"}

_granted, _denied = set(), set()      # per-task decisions for groups
_conversation = set()                 # groups you allowed for the whole conversation


def conversation_groups():
    """Groups whose 'yes' lasts until the conversation ends (config: permissions.conversation_groups)."""
    return set(config.get("permissions.conversation_groups", ["screen"]) or [])


def end_conversation(reason):
    """The conversation is over (window closed, sleep, stop, quit): conversation permissions end too."""
    if _conversation:
        groups = ", ".join(sorted(_conversation))
        _conversation.clear()
        _granted.clear()
        print(f"   [permission ended: {groups} ({reason})]")
        log_action("PERMISSION_ENDED", f"{groups}: {reason}")
        events.emit("permission", groups=[], reason=reason)


events.subscribe(lambda kind, data: end_conversation("stop") if kind == "stopped" else None)
_gui_answer = None
_ask_lock = threading.Lock()          # one question at a time (foreground task and background jobs)


def new_task():
    _granted.clear(); _denied.clear()
    _outside.pop(id(voice.interrupted), None)           # (background tasks keep theirs)
    _granted.update(_conversation)           # still allowed for this conversation


_question, _asked = 0, 0              # number of the question that is open now (0 = none), and of the last one


def gui_answer(ok, number=None):
    """The Approve / Deny buttons of the window and the phone. number: the question he saw when he pressed. A tap on an old card must never
    approve the next, other action. False = that question is over. (After NVIDIA NOCA: a confirmation belongs to one question; our own code.)"""
    global _gui_answer
    if not _question or number != _question:
        return False
    _gui_answer = bool(ok)
    return True


def allowed_folders():
    return [os.path.normcase(os.path.abspath(os.path.expandvars(p))) for p in config.get("allowed_folders", [])]


def path_allowed(path):
    real = os.path.normcase(os.path.realpath(path))
    return any(real == a or real.startswith(a.rstrip("\\/") + os.sep) for a in allowed_folders())


def effective_risk(tool_name, declared, builtin=True):
    """config.yaml risk_overrides can change a tool's level. Built-in tools can only be made stricter."""
    override = (config.get("risk_overrides", {}) or {}).get(tool_name)
    if override not in LEVEL:
        return declared
    if (builtin or tool_name.startswith("mcp_")) and LEVEL[override] < LEVEL[declared]:      # (MCP tools are allowed one by one: core/mcp_login.py notices when they change)
        return declared
    return override


last_answer_at = 0.0          # when he last answered a permission question (a late extra 'yes' is not a new request)


def _ask(question, strong, seconds, cancel=None):
    """Say the question, then wait for a spoken answer given AFTER the question, or a GUI button."""
    global _gui_answer
    global last_answer_at
    cancel = cancel or voice.interrupted
    reasked = False
    with voice.expect_answer():
        asked_at = time.time()          # an answer given while he is still asking counts too
        voice.say(question, wait=False)
        voice.wait_speech(30)
        from core import phone                          # the phone page is open: give time to tap Approve there
        end = time.time() + (max(seconds, 45) if events.gui_active or phone.phone_recent() else seconds)
        try:
            hard_end = end + 12
            while time.time() < end or (voice.busy_hearing() and time.time() < hard_end):
                if _gui_answer is not None:
                    return _gui_answer, "(button)"
                if cancel.is_set():
                    return False, "(stopped)"
                text = voice.next_text(0.2, after=asked_at)
                if text:
                    low = text.lower()
                    if strong:
                        ok = bool(STRONG_YES.search(low)) and not re.search(r"\b(no|don't|not)\b", low)
                        if not ok and understand_answer(text) and not reasked:
                            reasked = True               # a plain 'yes' to a DANGEROUS action: remind him of the words
                            voice.say("For this one I need you to say: yes confirm.", wait=False)
                            asked_at = time.time()
                            end = time.time() + 15
                            hard_end = end + 12
                            continue
                        return ok, text
                    ok = understand_answer(text)
                    if ok is None and voice.name_only() and voice.strip_wake(text)[1] and len(voice.strip_wake(text)[0].split()) >= 2:
                        voice.request_stop("Hey Jarvis")     # not an answer: he wants something else now
                        voice.put_back(text)
                        return False, "(stopped)"
                    if ok is None and not reasked:
                        reasked = True                   # not clear: ask once more instead of guessing
                        voice.say("Sorry sir, is that a yes or a no?" if not voice.has_arabic(text) else "نعم أم لا؟",
                                  wait=False)
                        asked_at = time.time()
                        end = time.time() + 12
                        hard_end = end + 12
                        continue
                    return bool(ok), text
            return False, ""
        finally:
            pass


_last_timeout = None   # (tool, summary, risk, time) of the last question that got no answer in time


def _late_approval(tool_name, risk, summary):
    """He answered the very same question a moment too late: use that answer instead of asking again.
    Only for exactly the same tool and action he was just shown, within a minute, and a DANGEROUS one still
    needs 'yes confirm' in what he said."""
    global _last_timeout
    lt, late = _last_timeout, voice.late_yes
    if not lt or not late or (lt[0], lt[1], lt[2]) != (tool_name, summary, risk):
        return None
    if late[1] < lt[3] or time.time() - lt[3] > 60:
        return None
    text = late[0]
    if risk != CONFIRM and not STRONG_YES.search(text.lower()):
        return None
    if risk == CONFIRM and not understand_answer(text):
        return None
    _last_timeout, voice.late_yes = None, None
    return text


# Still asked with permissions.ask = important: what cannot be taken back (send, post, buy, delete in an app). MCP tools come from others.
IMPORTANT = ("ask_permission", "freefall_risky_step", "mcp_")


_knows = set()                        # (task, group) he allowed after such a warning
_outside = {}                         # id of the task's stop signal -> the orders found in outside text


def orders_found(cancel, piece):
    """A page, mail or file read in this task gives orders to the assistant: from now on every action of this task is asked, whatever he set.
    (Text checks of NVIDIA NOCA look at the user's words only; watching what comes from outside is Jarvis's own addition.)"""
    found = _outside
    if len(found) > 20:
        found.pop(next(iter(found)))
    found[id(cancel)] = piece
    for k in [k for k in _knows if k[0] == id(cancel)]:
        _knows.discard(k)


def under_orders(cancel):
    return _outside.get(id(cancel), "")


def no_question(tool_name, risk, cancel=None):
    """He does not want to be asked for ordinary things (his choice, 24 Dec 2026). DANGEROUS always asks."""
    if cancel is not None and under_orders(cancel):
        return False
    return risk == CONFIRM and config.get("permissions.ask", "all") == "important" and not tool_name.startswith(IMPORTANT)


def unanswered():
    """The last question ran out of time (he did not say no)."""
    return bool(_last_timeout) and time.time() - _last_timeout[3] < 60


def check(tool_name, risk, summary, group=None, details=None, background=False, cancel=None):
    """Return True if the action may run. Asks you when needed.
    details: the exact command / code / email text, shown in full before a DANGEROUS action."""
    global last_answer_at, _last_timeout
    if risk == SAFE:
        return True
    if no_question(tool_name, risk, cancel):
        log_action("ALLOWED", f"{risk} {tool_name}: {summary} | not asked (permissions.ask)")
        return True
    warned = under_orders(cancel) if cancel is not None else ""
    if warned and group and (id(cancel), group) in _knows:
        warned = ""                                      # he was warned and said yes to this group already
    if warned:
        details = (f"CAREFUL: something read in this task gives orders to me: \"{warned}\". Allow this only if YOU want it.\n" + (details or ""))
        print(f"   [careful: outside text gives orders: {warned}]")
    if group and risk == CONFIRM and not background:
        if group in _granted and not warned: return True
        if group in _denied: return False
    late = _late_approval(tool_name, risk, summary)
    if late:
        print(f"   [approved by your late answer: {late}]")
        log_action("APPROVED", f"{risk} {tool_name}: {summary} | late answer to the same question: {late}")
        last_answer_at = voice.answer_time = time.time()
        if group and risk == CONFIRM and not background:
            _granted.add(group)
            if group in conversation_groups():
                _conversation.add(group)
        return True
    global _question, _asked, _gui_answer
    with _ask_lock:
        _asked += 1
        _gui_answer, _question = None, _asked            # (emptied before anybody can see the question: a quick tap is not lost either)
        hint = "Say yes / no" if risk == CONFIRM else "Say 'yes confirm' to approve"
        events.emit("approval", risk=risk, tool=tool_name, summary=summary, hint=hint, number=_question,
                    details=details or "", background=background)
        prefix = "For a background job: " if background else ""
        if risk == CONFIRM:
            lasting = group in conversation_groups() and not background
            question = (f"{prefix}Sir, this task needs me to {GROUPS.get(group, group)}. Allow it "
                        f"{'for this conversation' if lasting else 'for this task'}?"
                        if group in GROUPS else f"{prefix}Sir, should I {summary[:160]}?")
            print(f"   [CONFIRM] {tool_name}: {summary}")
            if warned:
                question = "Sir, careful: a text I read gives orders to me. " + question
            ask = question, False, 10
        else:
            print("\n   ================ DANGEROUS ACTION ================")
            print(f"   Tool:   {tool_name}")
            print(f"   Action: {summary}")
            if details:
                for line in str(details).splitlines()[:40]:
                    print(f"   | {line}")
            print("   Say 'yes confirm' to approve (or press Approve). Anything else cancels.")
            print("   ==================================================\n")
            spoken = f"{prefix}Sir, this is a dangerous action: {summary[:160]}."
            if details and events.gui_active:
                spoken += " The full details are on screen."
            ask = spoken + " Say yes confirm to approve.", True, 15
        try:
            ok, answer = _ask(*ask, cancel)
        finally:
            _question = 0
        events.emit("approval_done", approved=ok)
    print("YOU:", answer or "(nothing heard)")
    if answer == "":
        _last_timeout = (tool_name, summary, risk, time.time())
        voice.timed_out_at = time.time()
    else:
        last_answer_at = voice.answer_time = time.time()
    if warned and group and ok:
        _knows.add((id(cancel), group))
    if group and risk == CONFIRM and not background:
        (_granted if ok else _denied).add(group)
        if ok and group in conversation_groups():
            _conversation.add(group)             # lasts until the conversation ends (see end_conversation)
            events.emit("permission", groups=sorted(_conversation), reason="allowed")
    log_action("APPROVED" if ok else "DENIED", f"{risk} {tool_name}: {summary} | answer: {answer}")
    if not ok and answer == "":
        voice.say("No answer, so I did not do it.")
    return ok
