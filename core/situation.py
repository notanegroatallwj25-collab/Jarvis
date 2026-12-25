"""What is REALLY going on right now, for the brain: what is being made or running, what finished, what is left open.

Without this he guessed about his own work (25 Dec): "did you finish the game?" started a second build, "how long do you need?" got an invented
"7 minutes", and a web game was called "Python and Pygame". Every line here is read from the running program, nothing is remembered by an AI."""
import re, time
from core import followup

# questions about his own work: they want an answer, never a new job
STATUS = re.compile(
    r"(?i)\b(?:did|have|are|r) (?:you|u) (?:\w+ )?(?:finish\w*|done|ready|complete\w*|made? it|make it)\b|\b(?:is|was) (?:it|that|the \w+|my \w+) (?:\w+ )?(?:done|ready|finished|complete)\b|"
    r"\bhow (?!.*\btakes? to (?!finish|complete|be\b|make (?:it|that|this)|build (?:it|that|this)))(?:long|much (?:more |longer )?time|much longer|far)\b.{0,40}\b(?:need|take|left|finish|done|remain\w*|are you|is it|until|till|will)\b|\bhow much (?:do you need|longer)\b|"
    r"\bwhat (?:are|r) (?:you|u) (?:doing|making|building|creating|working on|using)\b|\bwhat (?:u|you) (?:r |are )?(?:doing|making|building|using)\b|"
    r"\bwhat (?:did|do) (?:you|u) use\b|\bwhich (?:tool|language|program|engine)s? (?:did|are|do) (?:you|u)\b|\bwhere (?:did|have|is|are) (?:you|u|the|my)\b.{0,30}\b(?:sav\w+|put|folder|files?)\b|"
    r"خلصت|جهزت|جاهز[ةه]?\s*[؟?]|شو (?:عم )?(?:ب?تعمل|بتسوي)|قديش (?:بدك|ضل|باقي)|كم (?:بدك|ضل|باقي)")
WHEN_DONE = re.compile(r"(?i)\b(?:when|once|as soon as|after|if)\b.{0,12}\b(?:you|u|it|it'?s|you'?re|that|the (?:game|website|site|page|app|application|project|program|script|model|picture|image|video|song|music|document|report|presentation|file|job|task|work|research|build))\b.{0,14}\b(?:done|finish\w*|ready|complete\w*)\b|(?:لما|بس|عندما) (?:ت?خلص|ت?جهز|تنتهي)")
# a command next to it means new work: "add a score and tell me when you are finished", "did you finish? now make me a tetris game"
_NEW = re.compile(r"(?i)\b(?:make|build|create|code|write|generate|design|draw|another|new one|start|add|change|fix|repair|improve|update|edit|open|close|fill|play|pause|set|put|remove|delete|send|click|press|type|search|"
                  r"look up|research|find|download|upload|install|organi[sz]e|tidy|clean|move|copy|rename|turn|remind|launch|run|convert|translate|summari[sz]e|compare|calculate|record|read|save|do)\b|"
                  r"(?:^|\s)و?(?:[اإأ]?عمل|اصنع|صمم|سوي|برمج|افتح|سكر|شغل|اكتب|ارسم|ابعت|ابحث|دور|احذف|امسح|ضيف|غير|صلح|رتب|ذكرني|حط|نزل|انقل)(?:لي|ي|ها|ه)?(?=\s|$)")
_WHAT_FOR = re.compile(r"(?i)^\W*(?:(?:me|for|you|it|the \w+) )*to \w+(?: (?:it|that|this|the \w+|my \w+))?")       # "what are you using [to build it]"


def about_own_work(text):
    """He asks how the work is going (or wants to be told at the end). Not: 'when you are done, make another one'."""
    t = text or ""
    if WHEN_DONE.search(t):
        return not _NEW.search(WHEN_DONE.sub(" ", t))
    m = STATUS.search(t)
    return bool(m) and not _NEW.search(t[:m.start()] + " " + _WHAT_FOR.sub(" ", t[m.end():]))


def _span(seconds):
    m = int(seconds // 60)
    return f"{int(seconds)} seconds" if m < 1 else f"{m} minute{'s' if m != 1 else ''}" if m < 90 else f"{m // 60} hours {m % 60} minutes"


def running():
    """[(name, seconds, last progress line, how it is made)] of everything that works in the background now."""
    from core import builder, jobs
    out, now = [], time.time()
    cur = dict(builder.current)
    active = [j for j in jobs._jobs.values() if j.status == "running"]
    for j in active:
        mine = j.kind == "build" and cur.get("what") == j.name
        last = re.sub(r"^\d\d:\d\d:\d\d ", "", j.log[-1])[:100] if j.log else ""
        waits = j.kind == "build" and bool(cur) and not mine
        out.append((j.name, now - j.started, "waits until the other one is finished" if waits else last, cur.get("tech", "") if mine else ""))
    if cur and not any(j.kind == "build" for j in active):
        out.append((cur.get("what", "something"), now - cur.get("since", now), "", cur.get("tech", "")))
    return out


def finished(hours=3):
    from core import jobs
    now = time.time()
    done = [j for j in jobs._jobs.values() if j.status != "running" and j.ended and now - j.ended < hours * 3600]
    return [(j.name, j.status, now - j.ended, j.result) for j in sorted(done, key=lambda j: j.ended)][-4:]


_TECH = re.compile(r"(?i)\b(python|pygame|unity|unreal|godot|c#|c\+\+|java|html5?|javascript|three\.?js|react|swift|kotlin)(?!\w)")


def false_tech(text, reply):
    """He asks about the thing that is being made, and the answer names another technology than the real one. A note for the brain, or ''."""
    tech = next((t for _, _, _, t in running() if t), "")
    if not tech or not about_own_work(text):
        return ""
    real = {t.lower() for t in _TECH.findall(re.sub(r"(?i)\bnot \S+", " ", tech))}
    said = {t.lower() for t in _TECH.findall(re.sub(r"(?i)\b(?:not|no|without|instead of|rather than) (?:with |in |using )?\S+", " ", reply or ""))}
    if not real or not said or said & real or ("web" in tech.lower() and said <= {"html5", "three.js", "threejs"}):
        return ""
    return f"[Check before you finish: you said {', '.join(sorted(said))}, but that is not true. It is made as: {tech}. Answer him again with the truth. Never mention this check to him.]"


def block(text=""):
    """The lines for the system prompt."""
    lines = []
    try:
        run, done = running(), finished()
    except Exception:
        run, done = [], []
    for name, secs, last, tech in run:
        lines.append(f"- RUNNING, not finished: {name[:120]}, for {_span(secs)} now" + (f"; made as: {tech}" if tech else "") + (f"; last step: {last}" if last and last != "started" else ""))
    for name, status, ago, result in done:
        lines.append(f"- {'FINISHED' if status == 'done' else status.upper()} {_span(ago)} ago: {name[:120]}: {result[:160]}")
    asks = about_own_work(text)
    if asks:
        try:                                                      # what he made before, and with what
            from core import builder
            from tools.builder_tools import _IS
            for p in builder.projects()[:2]:
                lines.append(f"- Made earlier: {p['title']} ({_IS.get(p['kind'], p['kind'])}), saved in {p.get('folder', 'Documents/Jarvis Creations')}")
        except Exception:
            pass
    if asks and not run:
        lines.insert(0, "- Nothing runs in the background right now. Never say that you are working on, watching or making something.")
    p = followup.pending()
    if p:
        lines.append(f"- LEFT OPEN {_span(time.time() - p['at'])} ago: \"{p['request'][:120]}\" ({p['why']})")
    if not lines:
        return ""
    return ("\nWHAT IS REALLY GOING ON (the only truth about your own work: never invent progress, tools, or things you did):\n" + "\n".join(lines) +
            ("\nHow long it still takes is unknown: say that, never a number of minutes. He is told by itself, on the phone too if that is on, when it is finished: "
             "no reminder and no second job for that." if run else ""))
