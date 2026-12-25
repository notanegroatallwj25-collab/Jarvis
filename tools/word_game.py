"""Plays 'Guess The Word' / Wordle in the browser window by itself, until it wins.

24 Dec: the brain played it blind (words that never arrived, colours ignored, 6 to 10 seconds per try). The page tells screen readers
exactly what each tile is ('C correct', 'R present', 'N absent'), so no picture, no mouse and no AI are needed: the tiles are
read through Windows, the letters are pressed as the page's own buttons, and the next word follows from all colours so far.
Word list: core/words5.txt (ENABLE, public domain, most used words first)."""
import collections, functools, math, os, re, time, webbrowser
from core import voice
from core.config import ROOT
from core.tool_registry import tool, ToolError
from tools.screen import CONTROL

URL = "https://www.guesstheword.org"
TITLE = re.compile(r"(?i)guess the word|wordle")
TILE = re.compile(r"(?i)([a-z]),? (correct|present|absent)")
ANY_TILE = re.compile(r"(?i)empty|[a-z],? (?:typed|correct|present|absent)")
OPENERS = ("slate", "crane", "trace")


@functools.lru_cache(1)
def words():
    with open(os.path.join(ROOT, "core", "words5.txt"), encoding="ascii") as f:
        return f.read().split()


@functools.lru_cache(1)
def weights():
    """How likely each word is the answer: common words first; plurals are hardly ever chosen."""
    return {w: (0.15 if w.endswith("s") and not w.endswith("ss") else 1.0) / (1 + (i / 900) ** 2) for i, w in enumerate(words())}


def score(guess, answer):
    """The colours the game shows: c = right place, p = elsewhere in the word, a = not (or not again) in it."""
    out, left = ["a"] * len(guess), collections.Counter()
    for i, (g, a) in enumerate(zip(guess, answer)):
        if g == a:
            out[i] = "c"
        else:
            left[a] += 1
    for i, g in enumerate(guess):
        if out[i] == "a" and left[g] > 0:
            out[i] = "p"; left[g] -= 1
    return "".join(out)


def possible(tries, banned=()):
    return [w for w in words() if w not in banned and all(score(g, w) == s for g, s in tries)]


def next_word(tries, banned=()):
    """The word that tells most about what is left; None when no known word fits."""
    if not tries:
        return next((w for w in OPENERS + tuple(words()) if w not in banned), None)
    weight = weights()
    left = sorted(possible(tries, banned), key=lambda w: -weight[w])
    if len(left) < 3 or len(tries) >= 5:
        return left[0] if left else None
    likely, used = left[:200], {g for g, _ in tries}
    total = sum(weight[w] for w in likely)

    def value(g):
        groups = collections.Counter()
        for w in likely:
            groups[score(g, w)] += weight[w]
        return -sum(x / total * math.log2(x / total) for x in groups.values()) + weight.get(g, 0) / total      # a tie: one that can be right
    return max([w for w in left[:150] + words()[:700] if w not in banned and w not in used], key=value)


# ---------------------------------------------------------------- the page, through Windows
class Page:
    def __init__(self, hwnd):
        self.hwnd, self.buttons, self.tiles, self.wide = hwnd, {}, [], 5

    def look(self):
        """Reads tiles and buttons again. Only names of tiles and buttons are looked at, nothing else on the page."""
        import uiautomation as auto
        tiles, buttons, cells, stack, end = [], {}, 0, [(auto.ControlFromHandle(self.hwnd), False)], time.time() + 4
        while stack and time.time() < end:
            c, page = stack.pop()
            try:
                kind, name = c.ControlTypeName, c.Name or ""
                page = page or (kind == "DocumentControl" and bool(TITLE.search(name)))
                if page and ANY_TILE.fullmatch(name.strip()):       # a tile (its row is only a container)
                    cells += 1
                    m = TILE.fullmatch(name.strip())
                    if m:
                        tiles.append((m.group(1).lower(), {"correct": "c", "present": "p", "absent": "a"}[m.group(2).lower()]))
                    continue
                if page and kind in ("ButtonControl", "HyperlinkControl", "TabItemControl"):
                    buttons.setdefault(name.strip().lower(), c)
                    continue
                stack += [(k, page) for k in reversed(c.GetChildren())]
            except Exception:
                continue
        self.tiles, self.buttons, self.cells = tiles, buttons, cells
        popup = next((b for b in buttons if b.startswith("close ")), None)
        if popup and "q" not in buttons:               # the result (or the rules) lies over the board and hides it
            self.press(popup); time.sleep(0.4)
        return self

    def ready(self):
        return self.cells == 30 and {"q", "enter", "delete"} <= set(self.buttons)

    def tries(self):
        rows = [self.tiles[i:i + 5] for i in range(0, len(self.tiles) - len(self.tiles) % 5, 5)]
        return [("".join(l for l, _ in r), "".join(s for _, s in r)) for r in rows]

    def press(self, name, again=False):
        c = self.buttons.get(name)
        if not c:
            raise ToolError(f"The game's '{name}' button is gone. The page may be showing something in front of it.")
        try:                                           # waitTime=0: the library sleeps half a second after each press otherwise
            way = hasattr(c, "GetInvokePattern") and c.GetInvokePattern()
            way.Invoke(waitTime=0) if way else c.GetLegacyIAccessiblePattern().DoDefaultAction(waitTime=0)
        except Exception:                              # the page drew this button again (after a win): the old one is dead
            if again:
                raise ToolError(f"The game's '{name}' button does not react.")
            time.sleep(0.4)
            self.look()
            if name in self.buttons:                   # (a popup that closed itself is fine)
                self.press(name, again=True)

    def enter(self, word):
        """Types and sends a word. True when its colours are there, False when the game does not know the word."""
        end = time.time() + 4
        while "delete" not in self.buttons and time.time() < end and not voice.check_stop():      # the last result slid over the keyboard
            time.sleep(0.3); self.look()
        before = len(self.tiles)
        for _ in range(5):
            self.press("delete")                       # letters that are still standing there
        for l in word:
            self.press(l); time.sleep(0.02)
        self.press("enter")
        end = time.time() + 3.5
        while time.time() < end:
            time.sleep(0.25)
            self.look()
            if len(self.tiles) >= before + 5:
                return True
            if voice.check_stop():
                return True
        return False


def window():
    """The browser window that shows the game, or None."""
    from core import desktop
    from tools.apps import BROWSERS
    return next((w for w in desktop.windows() if w.exe in BROWSERS and TITLE.search(w.title)), None)


def play(page, rounds=6, stop=voice.check_stop, say=print):
    """(won, word, number of tries, rounds played)."""
    banned = set()
    for n in range(1, rounds + 1):
        tries = page.tries()
        if len(tries) >= 6 or (tries and tries[-1][1] == "ccccc"):          # an old, finished game: a new word
            find = lambda: next((b for b in ("new word", "unlimited") if b in page.buttons), None)       # the daily word has no 'new word'
            new, end = find(), time.time() + 4
            while not new and time.time() < end and not stop():      # the result is just sliding in or out
                time.sleep(0.3); page.look(); new = find()
            if not new:
                raise ToolError("This game is finished and I see no 'New word' button.")
            page.press(new)
            end, retry = time.time() + 8, time.time() + 1.5
            while page.look().tiles or not page.ready():
                if time.time() > end or stop():
                    raise ToolError("The new game did not start.")
                if time.time() > retry and page.tiles and find():         # the press was lost while the result was closing
                    page.press(find()); retry = time.time() + 1.5
                time.sleep(0.25)
        while True:
            tries = page.tries()
            if tries and tries[-1][1] == "ccccc":
                return True, tries[-1][0], len(tries), n
            if len(tries) >= 6 or stop():
                break
            word = next_word(tries, banned)
            if not word:
                say("   [no word I know fits: next round]"); break
            if not page.enter(word):
                banned.add(word); say(f"   [the game does not know '{word}']")
                if len(banned) > 25:
                    raise ToolError("The game does not take my words. The page may be showing something in front of it.")
                continue
            t = page.tries()
            if t and not stop():
                say(f"   [word game {n}.{len(t)}] {t[-1][0]} {t[-1][1]}")
        if stop():
            return False, "", len(page.tries()), n
        if len(page.tries()) < 6:                                            # gave up on this word
            page.press("new word" if "new word" in page.buttons else "unlimited"); time.sleep(1); page.look()
    return False, "", 6, rounds


def steady(page, stop, tries=3, wait=1.2):
    """play(), and when the page changed under his hands (the result sliding in or out): look again and go on from what the board shows."""
    for n in range(1, tries + 1):
        try:
            return play(page, stop=stop)
        except ToolError as e:
            if n == tries or stop():
                raise
            print(f"   [word game: {str(e)[:90]} Looking again.]")
            time.sleep(wait); page.look()


def many(page, stop, most=200, pause=1.2):
    """Round after round until he says stop. What it really won is counted."""
    wins = games = bad = 0
    while games < most and not stop():
        try:
            page.look()                                  # the result popup is closed here, and the buttons are new
            won, word, tries, _ = play(page, rounds=1, stop=stop)
        except ToolError:
            bad += 1                                     # a popup or a slow page: look again, twice in a row is enough
            if bad > 2:
                return f"I PLAYED {games} rounds and won {wins}. Then the page stopped answering."
            time.sleep(1.5); page.look(); continue
        if stop():
            break
        bad = 0; games += 1; wins += won
        print(f"   [non-stop: {wins} of {games} won]")
        end = time.time() + pause                        # he can see the word before the next one
        while time.time() < end and not stop():
            time.sleep(0.1)
    return f"I PLAYED {games} rounds and won {wins}."


def _quick(a, r, lang):
    m = re.match(r"I PLAYED (\d+) rounds and won (\d+)\.(.*)", r)
    if m:
        return f"لعبت {m[1]} جولة وفزت في {m[2]}." if lang == "ar" else f"I played {m[1]} rounds, sir, and won {m[2]}.{m[3]}"
    m = re.match(r"I WON: the word was (\w+), found in (\d) tr", r)
    if not m:
        return None
    return f"فزت! الكلمة {m.group(1)}، بـ {m.group(2)} محاولات." if lang == "ar" else f"I won, sir. The word was {m.group(1)}, in {m.group(2)} tries."


@tool("play_word_game", "Play 'Guess The Word' (guesstheword.org, Wordle) in his browser by yourself until you WIN. Opens the page when needed. "
      "Use it for 'play guess the word', 'play wordle', 'play the game until you win' when that game is open. Never play it with clicks or keys.",
      {"non_stop": {"type": "boolean", "description": "true = round after round until he says stop; default false = until one win"}}, required=[],
      quick=_quick, describe=lambda a: "play Guess The Word in your browser", **CONTROL)
def play_word_game(non_stop=False):
    mine = voice.interrupted                             # this job's own stop
    import uiautomation as auto
    from core import desktop
    win = window()
    if not win:
        webbrowser.open(URL)
        win = desktop.wait_for(window, 12, stop=voice.check_stop)
        if not win:
            raise ToolError("The game page did not open.")
    with auto.UIAutomationInitializerInThread():
        page = Page(win.hwnd)
        # a browser prepares this for Windows only after the first question, and not for a window that is hidden
        if not desktop.wait_for(lambda: page.look().ready(), 3, stop=voice.check_stop, step=0.4):
            desktop.focus(win.hwnd)
            if not desktop.wait_for(lambda: page.look().ready(), 6, stop=voice.check_stop, step=0.4):
                raise ToolError("I cannot read the game on that page. It must be the 5-letter game on guesstheword.org, in the tab that is in front.")
        if non_stop:
            return many(page, mine.is_set)
        won, word, tries, rounds = steady(page, mine.is_set)
    if won:
        return f"I WON: the word was {word.upper()}, found in {tries} tries" + (f", in round {rounds}." if rounds > 1 else ".")
    return "Stopped by the user." if mine.is_set() else f"I played {rounds} rounds and did not win. Tell him that honestly."
