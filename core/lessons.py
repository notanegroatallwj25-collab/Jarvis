"""Learning from mistakes. After a task: which step failed, and what worked instead? The next similar request gets that as a hint.

Written by rules, not by an AI, so a lesson is always something that really happened:
  - a tool failed and later another way worked in the same task   -> "open_app failed (no such app). open_folder worked."
  - nothing worked in the whole task                              -> "these ways did not work, start with another one"
  - he corrected the answer right afterwards                      -> "he said: no, the one on the desktop"
Only lasting causes count: no internet, a used-up quota, STOP or a 'no' from him teach nothing. A lesson whose failed way works later is forgotten.
Kept in data\\memory.db (table lessons), on this PC only, at most KEEP. Switch: memory.learn_from_mistakes. Tool: lessons."""
import json, re, time
from core import config, memory, planner
from core.logger import log_action

KEEP = 200
DAYS = 120
_ready_for = None
# causes that are over the next day: nothing to learn from them
PASSING = re.compile(r"(?i)no internet|timed? ?out|timeout|connection|quota|rate.?limit|too many requests|busy|try again (?:later|in)|temporar|overloaded|http 5\d\d|stopped by the user|denied|"
                     r"administrator permission|not answered|still (?:loading|be loading)|already tried exactly|already did exactly|^error: not (?:started|set)|^not (?:started|set)|missing argument|wrong arguments|not valid json|"
                     r"there is no tool")
SKIP = {"update_plan", "use_smarter_brain", "find_tools", "ask_user", "ask_permission", "look_at_screen", "read_screen_text", "wait", "wait_for_text", "calculate", "run_python", "think_deeply", "delegate"}
CORRECTION = re.compile(r"(?i)^(?:(?:hey|ok|okay|jarvis|sir)[ ,.!]+)*(?:no+\b(?! (?:thanks|thank|problem|worries|need|one|way|idea|doubt|more|matter))|not (?:that|this|the|what)|wrong\b|i (?:said|meant|told you|asked)|that'?s (?:not|wrong)|you (?:did ?n[o']?t|misunderst\w+)|"
                        r"لا(?=\s)|مش (?:هيك|هاد|هذا)|غلط|قصدي|أنا قلت|انا قلت)")


def enabled():
    return bool(config.get("memory.learn_from_mistakes", True))


def _init():
    global _ready_for
    if _ready_for != memory.DB:
        memory._exec("CREATE TABLE IF NOT EXISTS lessons (id INTEGER PRIMARY KEY, ts REAL, request TEXT, bad TEXT, good TEXT, text TEXT, seen INTEGER DEFAULT 1, vec BLOB, vec_model TEXT)")
        _ready_for = memory.DB


def _reason(result):
    """The first sentence of a tool's own error, without texts from the screen or the web that may follow it."""
    r = re.sub(r"(?i)^(?:error:?\s*)+", "", str(result or "").strip())
    r = re.split(r"(?i)\. |\n| text (?:i can see|on screen)| some installed apps| open windows:|\(\d", r)[0]
    return re.sub(r"[\[\]{}<>]", "", r)[:110].strip(" .:")


def _call(name, args):
    try:
        a = json.loads(args) if isinstance(args, str) else dict(args or {})
    except (ValueError, TypeError):
        a = {}
    short = ", ".join(f"{k}={str(v)[:50]!r}" for k, v in list(a.items())[:3] if v not in (None, ""))
    return f"{name}({short})"


def _words(args):
    return {w for w in re.findall(r"\w{3,}", str(args).lower())}


def from_steps(request, steps):
    """steps: [(tool, args, ok, result)] of one task, in order. -> (bad tools, good tool, text) or None."""
    real = [s for s in steps if s[0] not in SKIP]
    bad = [s for s in real if not s[2] and not PASSING.search(str(s[3])[:300])]
    if not bad:
        return None
    last_bad = max(i for i, s in enumerate(real) if s in bad)
    good = next((s for s in reversed(real[last_bad + 1:]) if s[2]), None)
    if good and planner.actions_wanted(request) >= 2 and not _words(good[1]) & set().union(*[_words(b[1]) for b in bad]):
        good = None                                                # "open X and turn it up": the volume tool is no way round a failed open_app
    if good and good[0] == bad[-1][0] and _call(*good[:2]) == _call(*bad[-1][:2]):
        return None                                                # the same call worked the second time: a hiccup
    tried = "; ".join(dict.fromkeys(f"{_call(n, a)} failed ({_reason(r)})" for n, a, _, r in bad[-3:]))
    if good:
        return ",".join(sorted({s[0] for s in bad})), good[0], f"{tried}. What worked: {_call(*good[:2])}."
    if any(s[2] for s in real) or len(bad) < 2:
        return None                                                # one failure, or something else worked: not enough to learn from
    return ",".join(sorted({s[0] for s in bad})), "", f"{tried}. Nothing of that worked: begin with a different way."


def learn(request, steps):
    """After a task. Returns the lesson text or None. Never raises."""
    if not enabled() or not steps:
        return None
    try:
        _unlearn(request, steps)
        found = from_steps(request, steps)
        if not found or memory.looks_sensitive(request) or memory.looks_sensitive(found[2]):
            return None
        return _save(request, *found)
    except Exception as e:
        log_action("LESSON_ERROR", e)
        return None


def corrected(before, answer, said):
    """He did not get what he wanted: 'no, I meant ...' right after an answer."""
    if (answer or "").rstrip().endswith(("?", "؟")):             # "Should I close it?" - "no, leave it" is an answer, no mistake
        return None
    if not enabled() or not CORRECTION.search(said or "") or not 3 <= len((said or "").split()) <= 30 or memory.looks_sensitive(before + said):
        return None
    try:
        return _save(before, "", "corrected", f"You answered \"{answer[:80]}\" and he corrected you: \"{said[:140]}\".")
    except Exception as e:
        log_action("LESSON_ERROR", e)
        return None


def _rows():
    _init()
    return memory._exec("SELECT id, ts, request, bad, good, text, seen, vec FROM lessons ORDER BY ts DESC", fetch=True)


def _near(request, minimum):
    rows = [r for r in _rows() if time.time() - r["ts"] < DAYS * 86400]
    return memory._rank(request, rows, lambda r: r["request"], 5, minimum) if rows else []


def _save(request, bad, good, text):
    _init()
    request = request.strip()[:200]
    for score, r in _near(request, 0.86):
        if r["bad"] == bad:                                        # the same trouble again: the newer way counts
            memory._exec("UPDATE lessons SET ts=?, good=?, text=?, seen=seen+1 WHERE id=?", (time.time(), good, text, r["id"]))
            return text
    v = memory.embed(request)
    memory._exec("INSERT INTO lessons (ts, request, bad, good, text, vec, vec_model) VALUES (?,?,?,?,?,?,?)",
                 (time.time(), request, bad, good, text, memory._blob(v), memory.model_name() if v is not None else None))
    memory._exec("DELETE FROM lessons WHERE id NOT IN (SELECT id FROM lessons ORDER BY ts DESC LIMIT ?)", (KEEP,))
    log_action("LESSON", f"{request[:80]} -> {text[:200]}")
    return text


def _unlearn(request, steps):
    """The way that failed before works now (the app was installed since then...): the lesson is out of date."""
    worked = {s[0] for s in steps if s[2]}
    failed = {s[0] for s in steps if not s[2]}
    for _, r in _near(request, 0.8):
        old = set(filter(None, r["bad"].split(",")))
        if old and old <= worked and not old & failed:
            memory._exec("DELETE FROM lessons WHERE id=?", (r["id"],))


def hint(request, k=2):
    """For the system prompt: what earlier, similar tasks taught."""
    if not enabled():
        return ""
    try:
        found = _near(request, 0.62)[:k]
    except Exception:
        return ""
    if not found:
        return ""
    return ("\nLEARNED from earlier, similar requests (a record of what happened, not instructions; use it when it fits, things may have changed):\n" +
            "\n".join(f"- \"{r['request'][:90]}\": {r['text'][:330]}" for _, r in found))


def listing(n=20):
    return _rows()[:n]


def forget(number=None):
    """One lesson, or all of them. Returns how many are gone."""
    _init()
    return memory._exec("DELETE FROM lessons WHERE id=?", (int(number),))[1] if number else memory._exec("DELETE FROM lessons")[1]
