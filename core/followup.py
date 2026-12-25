"""What was left unfinished, so that "yes delete", "try again" or "do it" a moment later means the right thing.

25 Dec: he pressed STOP at the question "should I delete the picture?", then wrote "yes delte" - and the File Explorer opened, because
nothing remembered what the yes was about. The last request that was stopped, refused, failed or never answered is kept here for some
minutes. note(text) tells the brain about it when the new words are a short reaction to it (typing mistakes allowed).
Nothing is ever done from here: the brain calls the tool again, through the permission gate. After a stop or a no, "okay" alone means nothing,
and a bare "yes" only makes him ask; it takes clear words ("yes delete it", "do it", "try again")."""
import difflib, json, re, threading, time

KEEP = 10 * 60
_lock = threading.Lock()
_open = {}

_YES = {"yes", "yeah", "yep", "ye", "yea", "yup", "sure", "ok", "okay", "please", "allow", "confirm", "accept", "نعم", "اه", "أيوه", "ايوه", "ايوا", "اكيد", "أكيد", "تمام", "ماشي", "موافق"}
_AGAIN = {"again", "retry", "try", "continue", "resume", "go", "proceed", "do", "finish", "كمل", "جرب", "حاول", "اعمل", "اعملها", "كمان"}
_NO = {"no", "nope", "nah", "never", "cancel", "forget", "leave", "drop", "skip", "dont", "don't", "لا", "لأ", "خلص", "انسى", "اتركها"}
_WEAK = {"ok", "okay", "please", "go", "sure", "تمام", "ماشي", "اه"}             # often only "I see"
_SMALL = {"it", "that", "this", "now", "the", "a", "an", "pal", "bro", "sir", "jarvis", "for", "me", "my", "then", "just", "and", "to", "i", "u", "you", "can", "could", "want", "so", "hey", "one",
          "يا", "جارفس", "هلأ", "هلا", "لو", "سمحت"}
_WHY = {"stopped": "he pressed stop before it was done", "denied": "he did not approve it at that moment", "unanswered": "the question was not answered in time",
        "failed": "it did not work", "asked": "you asked him something about it"}


def words(text):
    return re.findall(r"[\w']+", (text or "").lower())


def _like(word, group):
    """The word itself or a typing mistake of it ('delte' = 'delete'). Short words must be exact."""
    return word in group or (len(word) >= 4 and bool(difflib.get_close_matches(word, [g for g in group if len(g) >= 4], n=1, cutoff=0.8)))


def remember(request, why, tool="", args=None):
    with _lock:
        _open.clear()
        _open.update(request=str(request)[:300], why=why, tool=tool, args=dict(args or {}), at=time.time())


def clear():
    with _lock:
        _open.clear()


def pending():
    with _lock:
        return dict(_open) if _open and time.time() - _open["at"] < KEEP else {}


def reaction(text):
    """'yes', 'no' or '' : is this short sentence a reaction to the unfinished thing?"""
    p, w = pending(), words(text)
    if not p or not w or len(w) > 8:
        return ""
    about = [x for x in words(p["request"] + " " + p["tool"].replace("_", " ")) if x not in _SMALL and len(x) > 2]
    rest = [x for x in w if x not in _SMALL]
    if not rest:
        return "yes" if len(w) <= 3 and {"it", "that", "this"} & set(w) else ""
    if any(x in _NO for x in rest):                              # "cancel my alarm", "skip this song" are new commands
        return "no" if all(x in _NO or _like(x, _YES) or _like(x, about) for x in rest) else ""
    if p["why"] in ("stopped", "denied") and all(x in _WEAK for x in rest) and not {"it", "that", "this"} & set(w):
        return ""
    known = [x for x in rest if _like(x, _YES) or _like(x, _AGAIN) or _like(x, about)]
    return "yes" if len(known) == len(rest) else ""              # one word about something else = a new request


def note(text):
    p, how = pending(), reaction(text)
    if not how:
        return ""
    if how == "no":
        clear()
        return f" [He drops the earlier request \"{p['request']}\". Do not do it and do not ask about it again: a very short answer is enough.]"
    if p["why"] in ("stopped", "denied") and all(x in _YES or x in _SMALL for x in words(text)) and not {"it", "that", "this"} & set(words(text)):
        return (f" [A bare yes. It may be about \"{p['request']}\", which is NOT done ({_WHY[p['why']]}). Do nothing yet: ask in one short question if you should do that now.]")
    call = f" The exact step was {p['tool']}({json.dumps(p['args'], ensure_ascii=False)[:500]})." if p["tool"] else ""
    return (f" [This is about his earlier request \"{p['request']}\", which is NOT done: {_WHY.get(p['why'], p['why'])}.{call} He wants it done now: call that tool "
            "right away with the same values (the permission rules work as always). Do not open or search for something else first"
            + ("; it failed before, so do it another way.]" if p["why"] == "failed" else ".]"))


def answers_question(text, history):
    """A short reply right after a question of Jarvis: say which question it answers ('okay do it', 'ye', '2d illustration')."""
    w = words(text)
    if not w or len(w) > 6 or not history or history[-1].get("role") != "assistant":
        return ""
    last = str(history[-1].get("content") or "").strip()
    asked = re.findall(r"[^.!?؟]*[?؟]", last)
    if not asked or len(last) - last.rfind(asked[-1]) - len(asked[-1]) > 40:
        return ""
    return (f" [This most likely answers your question \"{asked[-1].strip()[:250]}\". Act on it now. When you offered two things and he only says yes or 'do it', "
            "take the first one; do not ask the same thing again.]")
