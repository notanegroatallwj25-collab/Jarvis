"""Jarvis teaches chess openings on the live board: ANY opening or gambit in the book (about 3,700 names), for White or Black, in three levels.
learn    = he plays every move of his side himself; Jarvis shows it with an arrow and says why; a wrong move is taken back and explained.
practice = the same without help: Jarvis picks a line, he finds the moves, wrong ones are corrected.
watch    = Jarvis plays the whole line for both sides and explains it; "Hey Jarvis" pauses it, "continue" goes on.
The lines, reasons, traps and mistakes come from tools\\_opening_course.py. No AI model writes them, so nothing is invented.
The lesson lives in the same saved game as normal chess (g["lesson"]), so the board window and the voice see one game."""
import os, random, re, sys, threading, time
import chess
from core import config, events
from core.tool_registry import tool, ToolError
from tools import _chess_explain as X, _opening_course as K, _opening_notes as N, _openings as B, chess_tools as C

PLAY_ON_ELO = 1400
PACE = 1.0                                   # the tests make the waiting shorter
MODES = ("learn", "practice", "watch")


# ---------------------------------------------------------------- the lesson on the board
def _his(L):
    return chess.WHITE if L["white"] else chess.BLACK


def _moves(L):
    return L["steps"]


def _step(board, L):
    return L["steps"][len(board.move_stack)]


def _reason(step):
    return " ".join(x for x in step[1:] if x)


def _cap(s):
    return s[:1].upper() + s[1:]


def _say(text):
    from tools import _chess_live
    _chess_live._say(text)


def course_of(L):
    c = K.by_key(L["course"])
    return K.for_level(c, L["level"]) if c else None


def _line_of(course, line):
    """The number of the line he means: a number, a name, 'trap', or None."""
    if line in (None, ""):
        return None
    lines = course["lines"]
    if isinstance(line, int) or str(line).strip().isdigit():
        n = int(line) - 1
        return n if 0 <= n < len(lines) else None
    want = B.plain(line)
    if re.fullmatch(r"(?:the )?(?:main|normal|first)(?: line| variation)?", want):
        return 0
    if re.fullmatch(r"(?:the |a |any )?traps?", want):
        return next((i for i, l in enumerate(lines) if l["trap"]), None)
    words = [w for w in want.split() if w not in ("the", "line", "variation", "when", "if", "plays", "with", "to", "a")]
    score = lambda l: sum(w in B.plain(l["name"]).split() for w in words)
    best = max(range(len(lines)), key=lambda i: score(lines[i]), default=0)
    return best if words and score(lines[best]) >= max(1, len(words) * 0.6) else None


def _prompt(board, L):
    """The words before his move: in 'learn' the move and its reason, in 'practice' nothing is given away."""
    if L["mode"] != "learn":
        return "Your move."
    step = _step(board, L)
    return f"Play {C.spoken(board, board.parse_san(step[0]))}. {_reason(step)}"


def start(opening, white=None, level="beginner", mode="learn", line=None, skip=False):
    """Put a lesson on the board. skip: begin where this line leaves the main line. Returns (board, g, what Jarvis says)."""
    white = opening.by_white if white is None else bool(white)
    level, mode = level if level in K.LEVELS else "beginner", mode if mode in MODES else "learn"
    course = K.for_level(K.get(opening, white), level)
    n = _line_of(course, line)
    surprise = n is None and mode == "practice"
    n = random.randrange(len(course["lines"])) if surprise else n or 0
    return _begin(course, n, level, mode, surprise, skip)


def _begin(course, n, level, mode, surprise=False, skip=False):
    C._wait_thinking()
    _halt.set()                                                   # a line he was watching ends here
    line, white = course["lines"][n], course["white"]
    board = chess.Board()
    L = {"id": time.time_ns(), "course": course["key"], "opening": course["name"], "moves": course["moves"], "white": white, "level": level, "mode": mode, "line": n, "name": line["name"],
         "steps": line["steps"], "trap": line["trap"], "surprise": surprise, "missed": [], "tries": 0, "done": False, "paused": False}
    g = {"jarvis": "black" if white else "white", "elo": None, "think": 1.0, "coach": True, "eval": 0, "best": "", "result": "", "said": "", "lesson": L}
    if skip and mode != "practice":
        for s in line["steps"][:max(0, line["start"] - 1)]:
            board.push_san(s[0])
    if board.turn != _his(L) and mode != "watch" and not L["done"]:
        board.push_san(_step(board, L)[0])                        # the other side has moved already
    side = X.side(white)
    L["from"] = len(board.move_stack)
    name = f"{course['name'].replace(':', ',')}. " + ("" if surprise or n == 0 and line["name"] == "Main line" else f"{line['name']}. ")
    if mode == "learn":
        about = "" if skip else course["about"]["idea"] + " "
        g["said"] = f"{name}{about}You play {side}. {_prompt(board, L)}"
    elif mode == "practice":
        first = f" I start with {C.spoken(chess.Board(), board.peek())}." if board.move_stack else ""
        g["said"] = f"Practice. {name}You play {side}. " + ("I choose the line and you find the moves." if surprise else "Find the moves.") + first + " Your move."
    else:
        g["said"] = f"Watch, sir. {name}{'' if skip else course['about']['idea']}"
    with C.game_lock:
        C._save(board, g)
    if mode == "watch":
        _run_watch(L["id"], g["said"])
    return board, g, g["said"]


def _finish(g):
    L = g["lesson"]
    L["done"] = True
    if L["mode"] == "practice":
        mine = [i for i in range(L["from"], len(L["steps"])) if (i % 2 == 0) == L["white"]]
        miss = len([i for i in L["missed"] if i in mine])
        return f"That is the end of the line: {L['name']}. " + ("All moves right without help. Well done, sir." if not miss else f"You found {len(mine) - miss} of {len(mine)} moves without help.")
    c = course_of(L)
    plan = c["about"]["white" if L["white"] else "black"] if c and not L["trap"] else ""
    return "That is the end of this line, sir. " + (f"Your plan from here: {plan} " if plan else "") + "Say next line, practise, or play on from here."


def play(board, g, move):
    """His move in a lesson. Returns (words, True when the other side must answer now). A wrong move is not played."""
    L = g["lesson"]
    ply = len(board.move_stack)
    if L["mode"] == "watch" and not L["done"]:
        raise ToolError("I am showing this line. Say continue to go on, or practise to play it yourself.")
    if L["done"] or ply >= len(L["steps"]):
        raise ToolError("This line is finished. Choose the next line, practise, or play on from here.")
    step = _step(board, L)
    want = board.parse_san(step[0])
    if move != want:
        L["tries"] += 1
        if ply not in L["missed"]:
            L["missed"].append(ply)
        g["coach_note"] = _wrong(board, L, move)
        help_now = L["mode"] == "learn" or L["tries"] >= 2
        g["said"] = f"{g['coach_note']} " + (f"The move is {C.spoken(board, want)}. {_reason(step)}" if help_now else "Try once more.")
        C._save(board, g)
        return g["said"], False
    board.push(want)
    L["tries"], g["coach_note"], g["hint"] = 0, "", ""
    if len(board.move_stack) >= len(L["steps"]):
        g["said"] = (f"{_reason(step)} " if L["mode"] == "practice" else "") + _finish(g)
        C._save(board, g)
        return g["said"], False
    g["said"] = ""
    C._save(board, g)
    return "", True


def _wrong(board, L, move):
    """Why his move is not the lesson's move: known words, another line of the book, or what Stockfish finds."""
    played, his = _sans(board), board.san(move)
    words = _cap(C.spoken(board, move))
    note = N.ALSO.get((" ".join(played), his))
    if note:
        return note
    slip = next((m for m in (K.by_key(L["course"]) or {}).get("mistakes", []) if m["at"] == " ".join(played) and m["bad"] == his), None)
    if slip:
        return f"{words} is a typical mistake here. {slip['why']}"
    try:
        kind, _, line, _ = X.verdict(board, move, seconds=0.2)
    except Exception:                                             # no engine: only what the book says
        return f"{words} is not the move of this line."
    if kind:
        return f"{words} is {'an' if kind[0] == 'i' else 'a'} {kind} here. {X.punished(board, move, line)}"
    other = B.name_of(played + [his])
    if his in B.children(played) and other and len(other.moves) == len(played) + 1:
        return f"{words} is good too. It is the {other.name.replace(':', ',')}, but not this line."
    return f"{words} can be played, but it is not this line."


def _sans(board):
    b, out = chess.Board(), []
    for m in board.move_stack:
        out.append(b.san(m)); b.push(m)
    return out


def answer(lesson_id):
    """The other side's book move. '' when the lesson on the board is another one by now."""
    with C.game_lock:
        board, g = C._load()
        L = (g or {}).get("lesson")
        if not L or L["id"] != lesson_id or L["done"] or board.turn == _his(L):
            return ""
        step = _step(board, L)
        move = board.parse_san(step[0])
        words = C.spoken(board, move)
        board.push(move)
        g["said"] = f"I play {words}."
        if L["mode"] == "learn":
            g["said"] += f" {_reason(step)} {_prompt(board, L)}"
        C._save(board, g)
        return g["said"]


def answer_soon(lesson_id):
    """The answer in the background (board window). 'thinking' is already on, so no second move can slip in."""
    def run():
        said = ""
        try:
            time.sleep(0.45 * PACE)                               # let him see his own move first
            said = answer(lesson_id)
        finally:
            C.thinking.clear()
        _say(said)
    threading.Thread(target=run, daemon=True, name="chess-lesson").start()


# ---------------------------------------------------------------- watching a line
_halt = threading.Event()                    # set: the line being shown stops (he spoke, pressed stop, or started something else)
_show_lock = threading.Lock()


def _on_event(kind, data):
    if kind == "stopped":
        _halt.set()


events.subscribe(_on_event)


def _wait_words(text):
    """Until the explanation has been said (or could have been read, when he is silent)."""
    from core import voice
    end = time.time() + 40
    if config.get("chess.speak_moves", True) and "--quiet" not in sys.argv and voice._pool is not None:
        _halt.wait(0.5)
        while (voice._speaking.is_set() or not voice._speech_q.empty()) and time.time() < end and not _halt.is_set():
            _halt.wait(0.1)
        _halt.wait(0.5 * PACE)
    else:
        _halt.wait(min(9.0, max(1.8, len(text) * 0.055)) * PACE)


def _run_watch(lesson_id, intro=""):
    def run():
        with _show_lock:                                          # the line shown before has really ended
            _halt.clear()
            _wait_words(intro)                                    # his introduction first
            while True:
                with C.game_lock:
                    board, g = C._load()
                    L = (g or {}).get("lesson")
                    if not L or L["id"] != lesson_id or L["done"] or L["mode"] != "watch":
                        return
                    if _halt.is_set():
                        L["paused"], g["said"] = True, "Paused, sir. Say continue when you are ready."
                        C._save(board, g)
                        return
                    step = _step(board, L)
                    move = board.parse_san(step[0])
                    words = f"{X.side(board.turn)} plays {C.spoken(board, move)}. {_reason(step)}"
                    board.push(move)
                    if len(board.move_stack) >= len(L["steps"]):
                        words += " " + _finish(g)
                    L["paused"], g["said"] = False, words
                    C._save(board, g)
                    done = L["done"]
                _say(words)
                if done:
                    return
                _wait_words(words)
    threading.Thread(target=run, daemon=True, name="chess-watch").start()


def pause():
    _halt.set()


def go_on():
    """'continue' after a pause. Returns the words, or None when nothing is paused."""
    with C.game_lock:
        board, g = C._load()
        L = (g or {}).get("lesson")
        if not L or L["mode"] != "watch" or L["done"]:
            return None
        _halt.set()                                               # also after a restart, when no thread shows it any more
        L["id"], L["paused"], g["said"] = time.time_ns(), False, "Going on, sir."
        C._save(board, g)
    _run_watch(L["id"], "Going on, sir.")
    return "Going on, sir."


# ---------------------------------------------------------------- the rest of the buttons
def hint(board, g):
    L = g["lesson"]
    if L["done"] or L["mode"] == "watch":
        raise ToolError("There is no move to show here.")
    step = _step(board, L)
    move = board.parse_san(step[0])
    if len(board.move_stack) not in L["missed"]:
        L["missed"].append(len(board.move_stack))
    g["hint"] = move.uci()
    g["said"] = f"The move is {C.spoken(board, move)}. {_reason(step)}"
    C._save(board, g)
    return move, g["said"]


def undo(board, g):
    L = g["lesson"]
    if L["mode"] == "watch" and not L["done"]:
        return "I am showing this line. Say Hey Jarvis to pause it."
    first = 0 if L["white"] else 1
    if len(board.move_stack) <= first:
        return "There is nothing to take back."
    board.pop()
    while board.turn != _his(L) and len(board.move_stack) > first:
        board.pop()
    if L["mode"] == "watch":
        L["mode"] = "learn"                                       # from a line he watched, he goes on by himself
    L["done"], L["tries"], g["hint"], g["coach_note"] = False, 0, "", ""
    L["from"] = min(L["from"], len(board.move_stack))
    g["said"] = "Taken back. " + _prompt(board, L)
    C._save(board, g)
    return g["said"]


def change(line=None, mode="", level="", white=None, step=0):
    """Another line, way, level or side of the same course. step = 1: the next line. Returns the words."""
    _, g = current()
    if not g:
        raise ToolError("There is no lesson on the board. Say which opening you want to learn.")
    L = g["lesson"]
    mode, level = mode or L["mode"], level if level in K.LEVELS else L["level"]
    if white is not None and bool(white) != L["white"]:
        return start(opening_of(L), white, level, mode, line)[2]
    course = K.by_key(L["course"])
    if not course:
        return start(opening_of(L), L["white"], level, mode, line)[2]
    course = K.for_level(course, level)
    n = _line_of(course, line)
    if line not in (None, "") and n is None:
        raise ToolError("This course has no such line. There are: " + "; ".join(f"{i}. {l['name']}" for i, l in enumerate(course["lines"], 1)))
    if step and len(course["lines"]) < 2:
        raise ToolError("The other lines of this opening are still being made, sir. They are ready in about a minute." if not course["ready"] else "This opening has only this line at this level. Try a higher level.")
    same = n is None
    n = (min(L["line"], len(course["lines"]) - 1) + step) % len(course["lines"]) if same else n
    if mode == "practice" and L["mode"] != "practice" and same and not step and L["done"] is False and len(C._load()[0].move_stack) <= L["from"]:
        return _begin(course, n, level, mode)[2]
    return _begin(course, n, level, mode, skip=n != 0 and n != L["line"])[2]


def opening_of(L):
    o = B.name_of(L["moves"])
    return B.Opening(o.eco if o else "", L["opening"], tuple(L["moves"]))


def play_on(elo=None):
    """The lesson ends and the position becomes a normal game. Returns (board, g, words, Jarvis must move)."""
    C._wait_thinking()
    _halt.set()
    with C.game_lock:
        board, g = C._load()
        if not (g or {}).get("lesson"):
            raise ToolError("There is no lesson on the board.")
        if board.is_game_over():
            raise ToolError("This line ended with the end of the game. Take a move back, or choose another line.")
        elo = int(elo) if elo else PLAY_ON_ELO
        cp, best = C.evaluate(board)
        g.pop("lesson")
        mine = board.turn == (chess.WHITE if g["jarvis"] == "white" else chess.BLACK)
        g.update(elo=elo, eval=cp, best=board.san(best) if best else "", coach_note="", hint="", said=f"We play on from here, sir. Level {C.level_name(elo)}." + ("" if mine else " Your move."))
        C._save(board, g)
        return board, g, g["said"], mine


def arrows(board, g):
    """What the board shows: the move to play now (learn, or after two wrong tries)."""
    L = g["lesson"]
    if L["done"] or L["mode"] == "watch" or board.turn != _his(L) or len(board.move_stack) >= len(L["steps"]) or (L["mode"] == "practice" and L["tries"] < 2):
        return []
    return [board.parse_san(_step(board, L)[0]).uci()]


def view(board, g):
    """The lesson for the board window."""
    L = g["lesson"]
    c = course_of(L) or {"lines": [], "mistakes": [], "about": {}, "ready": True}
    hidden = L["surprise"] and not L["done"]
    return {"opening": L["opening"], "white": L["white"], "level": L["level"], "mode": L["mode"], "line": -1 if hidden else L["line"], "name": "Surprise line" if hidden else L["name"], "trap": L["trap"] and not hidden,
            "step": len(board.move_stack), "total": 0 if hidden else len(L["steps"]), "done": L["done"], "paused": L["paused"], "making": not c["ready"],
            "lines": [{"name": l["name"], "trap": l["trap"]} for l in c["lines"]], "about": c["about"], "mistakes": [{k: m[k] for k in ("after", "words", "why")} for m in c["mistakes"]]}


def current():
    board, g = C._load()
    return (board, g) if (g or {}).get("lesson") else (None, None)


def brain_note(board, g):
    v = view(board, g)
    a = v["about"]
    lines = "; ".join(f"{i}. {l['name']}" for i, l in enumerate(v["lines"], 1))
    return (f"\nCHESS LESSON on the live board: {v['opening']}, he plays {X.side(v['white'])}, level {v['level']}, way {v['mode']}, line '{v['name']}', {v['step']} moves done"
            + (", the line is finished" if v["done"] else "") + f". Moves: {C._moves_text(board)}. Now: {g.get('said', '')[:300]}\nIdea: {a.get('idea', '')} White's plan: {a.get('white', '')} "
            f"Black's plan: {a.get('black', '')} Watch out: {a.get('watch', '')}\nLines: {lines}.\nFor another line, level, side, practise, watch, continue, play on: chess_lesson. His spoken moves: chess_move. "
            "For 'why', 'what if' and 'what is the plan': chess_explain. Only talk about real moves; never invent a line.")


# ---------------------------------------------------------------- by voice, without AI
_TEACH = re.compile(r"(?i)\b(?:teach|learn|explain|lessons?|study|tutorial|how (?:do|can|to|should) (?:i |you )?play|show|watch|demonstrate|practi[cs]e|train(?:ing)?|drill|quiz|test me|play (?:me )?the (?:full |whole )?(?:main )?line)\b|علمني|علّمني|فرجيني|ورجيني|دربني")
_NOT = re.compile(r"(?i)youtube|video|chess\.com|\bdon'?t\b|\bdo not\b|\bstop\b|\bwho\b|\bwhen\b|history|\bis (?:the|a|an) |\?.*\bor\b|\bcompare|\bdifference|\bbetter\b|\bopen (?:the )?(?:book|page|web)")
_KIND = r"(?:openings?|gambits?|counter ?gambits?|defen[cs]es?|attacks?|variations?|systems?|games?|traps?)"
_LEVEL = {"beginner": r"beginners?|easy|simple|basics?|new to", "intermediate": r"intermediate|medium|normal level", "advanced": r"advanced|expert|hard|deep|master"}


def _plain_name(text):
    """The sentence without his name, the side and the level."""
    t = re.sub(r"(?i)\b(?:hey |ok |okay )?(?:jarvis|sir|please)\b[, ]*", " ", text)
    return re.sub(r"(?i)\b(?:as|for|with|from) (?:the )?(?:white|black)(?:'s side| side| pieces)?\b|\b(?:for|as|at) (?:an? )?(?:beginners?|intermediate|advanced|experts?|masters?)(?: level| players?)?\b|\b(?:beginner|intermediate|advanced|expert)(?: level\b|\b(?! variation))", " ", t)


def _name_in(text):
    """The part of the sentence that names the opening."""
    t = _plain_name(text)
    m = re.search(rf"(?i)\b((?:[\w'’-]+ ){{1,6}}?{_KIND})\b(?: (?:accepted|declined))?", _after_verb(t))
    return (m.group(0) if m else _after_verb(t)).strip(" .,!?")


def _after_verb(t):
    m = None
    for m in _TEACH.finditer(t):
        break
    rest = t[m.end():] if m else t
    rest = re.sub(r"(?i)^.*?\bagainst\b", "", rest)
    return re.sub(r"(?i)^(?:[ ,]*(?:me|us|to|you|play|a|an|the|about|on|full|whole|complete|main|line|lines|lesson|lessons|of|in|how|i|want|my|with|live|board|step by step)\b)+[ ,]*", "", rest)


def understand(text):
    """Arguments for chess_lesson, or None: 'teach me the danish gambit', 'show me the main line of the caro kann', 'practise the najdorf as black'."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if len(t) > 220 or not config.feature("chess"):
        return None
    if _TEACH.search(t) and not _NOT.search(t) and B.mentions(t):
        found, sure = None, 0
        for name in (_after_verb(_plain_name(t)).strip(" .,!?"), _name_in(t)):       # the whole rest of the sentence, else the part with 'gambit', 'defense' ...
            if name and sure < 0.8:
                found, sure = B.find(name)
        if found and sure >= 0.8:
            low = t.lower()
            mode = "watch" if re.search(r"(?i)\b(?:show|watch|demonstrate)\b|\bplay (?:me )?the (?:full |whole )?(?:main )?line\b|فرجيني|ورجيني", t) else \
                "practice" if re.search(r"(?i)\b(?:practi[cs]e|train(?:ing)?|test|quiz|drill)\b|دربني", t) and not re.search(r"(?i)\bteach\b|\blearn\b", t) else "learn"
            args = {"action": "start", "opening": found.name, "mode": mode}
            side = re.search(r"\b(?:as|for|with|from) (?:the )?(white|black)\b", low)
            if side:
                args["side"] = side.group(1)
            elif re.search(r"\bagainst\b", low):                       # he meets it: the other side of the board
                args["side"] = "black" if found.by_white else "white"
            level = next((k for k, rx in _LEVEL.items() if re.search(rf"\b(?:{rx})\b", low)), None)
            return dict(args, level=level) if level else args
        return None
    from core import instant
    t = instant.plain(t)
    if len(t) > 60 or not re.match(r"(?i)(?:next|another|previous|continue|go on|keep going|carry on|again|repeat|play on|practi[cs]e|show|make it|harder|easier|كمل|التالي)\b", t):
        return None
    _, g = current()
    if not g or not _recent():
        return None
    L = g["lesson"]
    if re.fullmatch(r"(?i)(?:next|another)(?: line| one| variation| lesson)?|التالي", t):
        return {"action": "next"}
    if re.match(r"(?i)(?:continue|go on|keep going|carry on|كمل)\b", t) and L["mode"] == "watch" and not L["done"]:
        return {"action": "continue"}
    if re.fullmatch(r"(?i)(?:again|repeat)(?: (?:it|this|the line|this line|that))?", t):
        return {"action": "again"}
    if re.fullmatch(r"(?i)play on(?: from here)?", t):
        return {"action": "play_on"}
    if re.fullmatch(r"(?i)practi[cs]e(?: (?:it|this|this line|the line))?", t):
        return {"action": "again", "mode": "practice"}
    if re.fullmatch(r"(?i)show me (?:a|the|another) trap", t):
        return {"action": "again", "line": "trap", "mode": "learn"}
    m = re.fullmatch(r"(?i)(?:make it )?(harder|easier)", t)
    if m:
        i = K.LEVELS.index(L["level"]) + (1 if m.group(1).lower() == "harder" else -1)
        return {"action": "again", "level": K.LEVELS[max(0, min(2, i))]}
    return None


def _recent():
    from tools import _chess_live
    try:
        return _chess_live.window_open() or time.time() - os.path.getmtime(C.GAME_FILE) < 1800
    except OSError:
        return False


S = lambda d: {"type": "string", "description": d}


@tool("chess_lesson", "TEACH him ANY chess opening, gambit, defense or variation by name, step by step on the live board (ideas, plans of both sides, traps, mistakes). For 'teach me the "
      "Caro-Kann', 'train the Danish Gambit and correct me', 'show me the main line of the Najdorf'. learn = he plays each move with an arrow and the reason, wrong moves are taken back; "
      "practice = without help; watch = you play the line for him. In a running lesson: next (line), again (same line, or another line, mode, level or side), continue (after a pause), "
      "play_on (a real game from that position). list = popular openings. Never teach an opening with chess_new_game and chess_move.",
      {"action": {"type": "string", "enum": ["start", "next", "again", "continue", "play_on", "list"]},
       "opening": S("name of the opening, as he said it (for start)"),
       "mode": {"type": "string", "enum": list(MODES), "description": "learn (default), practice = test him, watch = only show"},
       "level": {"type": "string", "enum": list(K.LEVELS), "description": "beginner (default), intermediate, advanced: longer and more lines"},
       "side": {"type": "string", "enum": ["white", "black"], "description": "only if he says which side he wants to play"},
       "line": S("only for a special line of the lesson: its number or name, or 'trap'")},
      required=["action"], quick=lambda a, r, lang: r.split(" [", 1)[0])
def chess_lesson(action="start", opening="", mode="", level="", side="", line=""):
    from tools import _chess_live
    white = {"white": True, "black": False}.get(str(side).lower())
    if action == "list":
        return "Popular openings: " + ", ".join(N.POPULAR) + f". Any other opening works too: I know {len(B.book()[0])} names. [name a few that fit him, not all]"
    if action == "continue":
        said = go_on()
        if not said:
            raise ToolError("no line is paused")
        return said + " [the line is being shown and explained; say nothing more]"
    if action == "play_on":
        board, g, said, mine = play_on()
        if mine:
            C.thinking.set()
            _chess_live._reply_in_background(board, g)
        return said + " [a normal game now]"
    if action == "start" or opening:
        found, sure = B.find(opening)
        if not found or sure < 0.8:
            raise ToolError((f"There is no opening called {opening[:50]} in my book." if opening else "Which opening?") +
                            (f" Names that are close: {'; '.join(B.near(opening))}." if B.near(opening) else "") + " Ask him which one he means.")
        said = start(found, white, level or "beginner", mode or "learn", line or None)[2]
    else:
        said = change(line or None, mode, level, white, 1 if action == "next" else 0)
    try:
        _chess_live.open_window()
    except Exception as e:
        return said + f" [the board window could not open: {str(e)[:80]}]"
    return said + " [the lesson is on the live board and runs by itself; add nothing]"


@tool("chess_explain", "Explain a chess position like a coach: who is better, what is threatened, the best moves and WHY, and the plan of both sides. Or explain ONE move ('why is that bad', "
      "'what if I take on e5'): why it is good or bad and what is better. Uses the game or lesson on the live board (or the last finished game) unless a FEN or moves are given.",
      {"move": S("a move to explain, e.g. 'Nxe5' or 'knight takes e5'; 'last' = the last move that was played; empty = the whole position"),
       "position": S("optional FEN, PGN, or moves like '1. e4 e5 2. Nf3'")}, required=[])
def chess_explain(move="", position=""):
    if not position and not move:
        other = C.instead()
        if other:
            return other
    if position:
        board, me = C._board_from(position), None
    else:
        board, g = C._load()
        if board is None or not board.move_stack and C.last_game()[0] is not None and not g.get("lesson"):
            board, g = C.last_game()
        if board is None:
            raise ToolError("There is no position on the board. Start a game or a lesson, or give me the moves.")
        me = chess.BLACK if g["jarvis"] == "white" else chess.WHITE
    return explain(board, move, me)


def explain(board, move="", me=None):
    move = (move or "").strip()
    name = B.name_of(_sans(board)) if C._start(board) == chess.STARTING_FEN else None
    head = f"Opening: {name.name}. " if name and board.move_stack else ""
    if re.fullmatch(r"(?i)(?:the |my |his |your )?last(?: move)?", move):
        if not board.move_stack:
            raise ToolError("No move has been played yet.")
        before = board.copy(); m = before.pop()
        return head + X.about_move(before, m)
    if move:
        m = C.parse_move(board, move)
        return head + X.about_move(board, m)
    return head + X.report(board, me)
