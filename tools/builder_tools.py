"""Jarvis makes games, websites, apps and small programs himself (core/builder.py)."""
import os, time
from core import builder, events, unity_maker
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
_NOUN = {"unity": "the Unity game", "game": "the game", "website": "the website", "app": "the app", "script": "the program"}
_NOUN_AR = {"unity": "لعبة يونيتي", "game": "اللعبة", "website": "الموقع", "app": "التطبيق", "script": "البرنامج"}


_IS = {"unity": "Unity game, made with the real Unity editor", "game": "web game: HTML and JavaScript, not Unity, not Python", "app": "web app: HTML and JavaScript",
       "website": "website: HTML", "script": "Python program"}


def _made(a, result, lang):
    if not result.startswith("Started"):
        return None
    later = "waiting" in result
    if "Unity" in result and not later:
        return ("بلشت أعملها بيونيتي الحقيقي. بكتبها وببنيها وبجربها وبفتحها إلك لما تجهز." if lang == "ar" else
                "I'm making it with the real Unity, sir. I write it, build it, play it myself, and open it when it's ready.")
    if lang == "ar":
        return ("بخلص اللي بإيدي وببلش فيها فوراً." if later else "بلشت أعملها. بكتبها وبجربها بنفسي وبفتحها إلك لما تجهز، خلال كم دقيقة.")
    return ("I am still making something else, sir. Yours is next." if later else
            "I'm making it now, sir. I write it, test it myself, and open it when it's ready, in a few minutes.")


@tool("make_project", "MAKE something new for him: a game (any kind, 2D or 3D), a website or web page, an app or tool (calculator, timer, tracker, "
      "quiz, dashboard, animation...), or a Python script. It is designed, written, tested, repaired, saved in Documents\\Jarvis Creations and "
      "opened by itself, in the background. Put his WHOLE wish with every detail in 'wish'. When he only says 'make me a game', do not ask which: go. "
      "Unity: when he wants it made with Unity, keep the word Unity in the wish; it is then really built with the Unity editor, without opening Unity Hub. "
      "Do not use it for changing something made before (change_project) or for documents and pictures.",
      {"wish": S("everything he wants, in his own words plus details from the conversation"),
       "kind": {"type": "string", "enum": list(builder.KINDS), "description": "script = a Python program without a window; else game, website or app"},
       "name": S("only if he gave it a name")}, required=["wish", "kind"], quick=_made)
def make_project(wish, kind="app", name=""):
    if len(wish.strip()) < 3:
        raise ToolError("say what to make")
    asked = wish + "\n" + (events.task_text or "")
    other = unity_maker.OTHER.search(asked)
    if other:
        raise ToolError(f"I cannot build with {other.group(1)}. Tell him that plainly, and offer the same game with Unity or as a web game. Do not start another kind without his yes.")
    if kind in ("game", "app") and unity_maker.wanted(asked):
        try:
            unity_maker.ready()
        except unity_maker.NoUnity as e:
            raise ToolError(f"{e}. Tell him that plainly, and offer to make it as a web game instead. Do not start another kind without his yes.")
        kind = "unity"
    what = _NOUN.get(kind, "it")
    job, waiting = builder.start(what, lambda j: builder.make(wish, kind, j, name),
                                 lambda p: f"Your {dict(script='program', unity='Unity game').get(p['kind'], p['kind'])} is ready, sir: {p['title']}. I tested it and opened it for you.",
                                 _IS.get(kind, kind))
    return (f"Started job {job.id}: making {what}" + (" (waiting for another one to finish first)" if waiting else "") +
            f". What it will be: {_IS.get(kind, kind)}. It is NOT finished yet; he is told by itself when it is ready. Tell him only that you are on it: no time, no reminder.")


@tool("change_project", "CHANGE, extend or FIX a game, website, app or script you made before: 'make the enemies faster', 'add sound', 'make it blue', "
      "'the jump does not work'. Also his follow-up wishes right after you made something.",
      {"change": S("everything that should be different, in his words"), "project": S("its name; empty = the last one")},
      required=["change"], quick=_made)
def change_project(change, project=""):
    if builder.current and not project:                  # he talks about the one that is still being made
        what, tech = "it", builder.current.get("tech", "")
        def work(j):
            p = builder.find()
            if not p:
                raise builder.CannotBuild("there is nothing to change")
            return builder.change(p, change, j)
    else:
        p = builder.find(project)
        if not p:
            raise ToolError("I have not made anything like that yet. Use make_project." if not builder.projects() else
                            "No project with that name. There are: " + ", ".join(x["title"] for x in builder.projects()[:12]))
        if p["kind"] in ("game", "app") and unity_maker.wanted(change + "\n" + (events.task_text or "")):      # "now the same in Unity": a new project
            return make_project(p.get("request", p["title"]) + "".join("\n" + c["text"] for c in p.get("changes", [])) + f"\nNow with Unity: {change}", "game")
        what, work, tech = p["title"], lambda j: builder.change(p, change, j), _IS.get(p["kind"], p["kind"])
    job, waiting = builder.start(what, work, lambda p: f"I changed {p['title']}, sir, and opened it. Say undo the last change if you liked it better before.", tech)
    return (f"Started job {job.id}: changing {what}" + (" (waiting for another one to finish first)" if waiting else "") +
            ". It is NOT finished yet; he is told by itself when it is ready.")


@tool("my_projects", "The games, websites, apps and scripts you made for him: list them, open one, undo the last change of one, or show its folder.",
      {"action": {"type": "string", "enum": ["list", "open", "undo", "folder"]}, "project": S("its name; empty = the last one")}, required=["action"])
def my_projects(action="list", project=""):
    if action == "list":
        now = f"Being made right now: {builder.current['what']}, for {time.time() - builder.current['since']:.0f} seconds. " if builder.current else ""
        return now + (" | ".join(f"{p['title']} ({_IS.get(p['kind'], p['kind'])}, {time.strftime('%d %b', time.localtime(p['changed']))}, version {p.get('version', 1)})"
                                 for p in builder.projects()[:20]) or "Nothing has been made yet.")
    p = builder.find(project)
    if not p:
        raise ToolError("there is no such project")
    if action == "undo":
        if not builder.undo(p):
            raise ToolError(f"{p['title']} has no earlier version")
        builder.open_it(p)
        return f"{p['title']} is back to version {p['version']} and open."
    if action == "folder":
        os.startfile(p["folder"])
        return f"Opened the folder of {p['title']}: {p['folder']}"
    builder.open_it(p)
    return f"Opened {p['title']}."
