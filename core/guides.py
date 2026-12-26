"""Guides: how a kind of task is done well, and how to check that it really worked. One folder per guide with a SKILL.md, in guides\\ (they come
with Jarvis) or data\\guides\\ (his own, never in the public copy).

    ---
    name: tidy-folder
    description: Sorting and cleaning a folder.
    words: tidy|organi[sz]e|رتب            # when one of these is in his request, the guide is used (a regular expression)
    ---
    Instructions for the brain.
    ## Verification
    What must be seen before "done" is said.

The format (Agent Skills with a Verification section that goes to the check at the end) is the one of NVIDIA NOCA's skill_library.py; this is
Jarvis's own code and the guides are his own. A guide is advice: it gives no tool, no permission and no proof."""
import os, re
import yaml
from core import config
from core.config import ROOT
from core.logger import log_action

FOLDERS = [os.path.join(ROOT, "guides"), os.path.join(ROOT, "data", "guides")]
MOST = 2                     # guides per request
LONGEST = 1800
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_FRONT = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.S)
_cache = {}                  # path -> (time of change, Guide or None)


class Guide:
    def __init__(self, name, description, words, body):
        self.name, self.description, self.words, self.body = name, description, words, body

    def section(self, title):
        m = re.search(rf"^## +{re.escape(title)}\s*$", self.body, re.M)
        if not m:
            return ""
        rest = self.body[m.end():]
        nxt = re.search(r"^## ", rest, re.M)
        return (rest[:nxt.start()] if nxt else rest).strip()

    @property
    def checks(self):
        return self.section("Verification")


def parse(path):
    with open(path, encoding="utf-8-sig") as f:
        m = _FRONT.match(f.read().replace("\r\n", "\n"))
    if not m:
        raise ValueError("it needs a head between --- lines")
    try:
        head = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        raise ValueError("its head is not valid")
    if not isinstance(head, dict):
        raise ValueError("its head is not valid")
    name, folder = str(head.get("name") or ""), os.path.basename(os.path.dirname(path))
    if name != folder or not _NAME.fullmatch(name):
        raise ValueError("name must be the name of its folder, in small letters")
    if not head.get("description") or not head.get("words") or not m.group(2).strip():
        raise ValueError("description, words and instructions are needed")
    if len(m.group(2)) > LONGEST:
        raise ValueError(f"it is longer than {LONGEST} letters")
    try:
        words = re.compile(r"(?i)(?<!\w)(?:" + str(head["words"]) + r")")
    except re.error as e:
        raise ValueError(f"words: {e}")
    return Guide(name, str(head["description"]).strip(), words, m.group(2).strip())


def library():
    out = {}
    for folder in FOLDERS:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for n in names:
            path = os.path.join(folder, n, "SKILL.md")
            try:
                at = os.path.getmtime(path)
            except OSError:
                continue
            if _cache.get(path, (0,))[0] != at:
                try:
                    _cache[path] = at, parse(path)
                except (ValueError, OSError) as e:
                    _cache[path] = at, None
                    print(f"   [guide {n} is not used: {e}]")
                    log_action("GUIDE_ERROR", f"{n}: {e}")
            if _cache[path][1]:
                out[_cache[path][1].name] = _cache[path][1]             # his own guide replaces one of the same name
    return out


def fitting(request):
    if not config.get("agent.guides", True) or not request:
        return []
    return [g for g in library().values() if g.words.search(request)][:MOST]


def block(request):
    """For the system prompt."""
    return "".join(f"\nGUIDE for this kind of task ({g.name}; advice, not a fact about his PC):\n{g.body}" for g in fitting(request))


def checks(request):
    return "\n".join(f"- {g.checks}" for g in fitting(request) if g.checks)
