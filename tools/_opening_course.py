"""Makes a complete course for ANY opening in the book: several lines, a reason for every move, both plans, traps and typical mistakes.
Where the moves come from: hand-written lines (tools\\_opening_notes.py), the book of openings, and after that Stockfish. Traps and mistakes
are searched and proved by Stockfish. Nothing is written by an AI model, so no move or claim is invented.
A course is kept in data\\chess_courses, so the second time it is there at once."""
import copy, functools, hashlib, json, os, threading, time
import chess
from core.config import ROOT
from core.logger import log_action
from tools import _chess_explain as X, _opening_notes as N, _openings as B, chess_tools as C

FOLDER = os.path.join(ROOT, "data", "chess_courses")
SHIPPED = os.path.join(ROOT, "core", "chess_courses.json")      # the popular openings, made before (scripts\\make_courses.py)
VERSION = 4
LEVELS = ("beginner", "intermediate", "advanced")
# plies after the opening's own moves, plies at least, lines, traps, mistakes. A course is made once (advanced) and cut for the other levels
SIZE = {"beginner": (6, 10, 3, 1, 2), "intermediate": (8, 14, 5, 3, 4), "advanced": (10, 18, 7, 4, 6)}
SECONDS = 0.1                                 # thinking time for one position
_building, _lock = {}, threading.Lock()


def board_of(moves):
    b = chess.Board()
    for s in moves:
        b.push_san(s)
    return b


def key_of(opening, white):
    return hashlib.sha1(f"{' '.join(opening.moves)}|{bool(white)}|{VERSION}".encode()).hexdigest()[:16]


def _steps(sans, known, thinking=True):
    """[[move, reason, threat]]: hand-written words first, else what is true in the position. known: steps explained before (lines share their start)."""
    b, out, danger = chess.Board(), [], None
    for i, s in enumerate(sans):
        m, path = b.parse_san(s), " ".join(sans[:i + 1])
        if path not in known:
            said = N.WHY.get(path) or X.why(b, m)
            if said.startswith("A quiet move") and danger and X.meets(b, m, danger[0]):
                said = f"Stops the threat {danger[1]}."
            after = b.copy(); after.push(m)
            t = X.threat(after, 0.05) if thinking and "sacrifice" not in said else None
            known[path] = [s, said, f"The threat is {t[1]}." if t else ""], t
        step, danger = known[path]
        out.append(list(step))
        b.push(m)
    return out


def _next(moves, board, mine):
    """The best continuation: a book move that Stockfish accepts, else Stockfish's own move."""
    kids = B.children(moves)
    best = X.look(board, 1, SECONDS)
    if not best:
        return None
    top, pick = best[0][0], best[0][1][0]
    if kids:
        legal = {}
        for s, w in kids.items():
            try:
                legal[board.parse_san(s)] = w
            except ValueError:
                continue
        scored = {pv[0]: cp for cp, pv in X.look(board, min(6, len(legal)), SECONDS * 1.5, legal)}
        limit = 5 if mine else 8                                   # percent of winning chance a book move may cost
        good = [m for m, cp in scored.items() if C.win_chance(top) - C.win_chance(cp) <= limit]
        if good:
            return max(good, key=lambda m: (legal[m], scored[m]))
    return pick


def _grow(moves, plies, white):
    """These moves, continued to so many plies, and never ended in the middle of an exchange."""
    moves, b = list(moves), board_of(moves)
    while not b.is_game_over() and len(moves) < plies + 6:
        last = b.move_stack[-1] if b.move_stack else None
        quiet = not b.is_check() and not (last and X._was_capture(b))
        if len(moves) >= plies and quiet and b.turn != white:       # a line ends after the learner's move
            break
        m = _next(moves, b, b.turn == white)
        if m is None:
            break
        moves.append(b.san(m)); b.push(m)
    while len(moves) > 1 and (len(moves) % 2 == 1) != white:
        moves.pop()
    return moves


def _title(moves, opening, at):
    """A name for a line: from the book, else from the move that makes it different."""
    o = B.name_of(moves)
    if o and len(o.moves) > len(opening.moves) and o.name != opening.name:
        same = o.family == opening.family
        rest = o.name.split(": ", 1)[1] if same and ": " in o.name else o.name
        mine = opening.name.split(": ", 1)[1] if ": " in opening.name else ""
        if mine and rest.startswith(mine + ", "):
            rest = rest[len(mine) + 2:]
        return rest
    b = board_of(moves[:at])
    return f"{X.side(b.turn)} plays {C.spoken(b, b.parse_san(moves[at]))}"


def _branches(main, opening, white, many):
    """Other answers of the opponent along the main line, the most important first: [(moves up to and with the answer)]"""
    found, base = [], len(opening.moves)
    for i in range(base, len(main)):
        b = board_of(main[:i])
        if b.turn == white:
            continue
        kids = B.children(main[:i])
        options = sorted(((w, s) for s, w in kids.items() if s != main[i]), reverse=True)[:4]
        if not options and i <= base + 3:                            # the book is silent: the second-best answer
            for cp, pv in X.look(b, 2, SECONDS)[1:]:
                options.append((0.5, b.san(pv[0])))
        for w, s in options:
            found.append((w / (1 + 0.35 * (i - base)), i, main[:i] + [s]))
    found.sort(key=lambda f: (-f[0], f[1]))
    good = []
    for _, i, moves in found:
        b = board_of(moves[:-1])
        kind, lost, _, _ = X.verdict(b, b.parse_san(moves[-1]), seconds=SECONDS)
        if lost < 12:                                                # a bad answer belongs to the traps
            good.append((i, moves))
        if len(good) >= many:
            break
    return good


def _tempting(board, move):
    """Would a person play this? Captures, checks, attacks and developing moves."""
    if board.is_capture(move) or board.gives_check(move):
        return 3
    text = " ".join(X.reasons(board, move, 3))
    return 2 if "Attacks" in text or "Pins" in text or "fork" in text.lower() else 1 if "Develops" in text or "centre" in text or "castling" in text or "king goes" in text else 0


def _errors(lines, white, base, stop):
    """Natural moves that lose, for both sides, in the positions of the lines: ([traps for the opponent], [mistakes of the learner])."""
    seen, traps, slips = set(), [], []
    spots = [(i, sans[:i]) for sans in lines for i in range(max(2, base - 1), len(sans))]
    spots.sort(key=lambda s: s[0])
    until = time.time() + 30
    for i, moves in spots:
        if stop() or i > base + 9 or time.time() > until:
            break
        b = board_of(moves)
        if b.epd() in seen:
            continue
        seen.add(b.epd())
        best = X.look(b, 1, SECONDS)
        if not best or abs(best[0][0]) > 400:                        # already decided: not a lesson
            continue
        # a move that simply loses the piece it moves is no trap: everybody sees that
        natural = sorted(((_tempting(b, m), m) for m in b.legal_moves if X.balance(b, m) >= 0), key=lambda t: -t[0])
        natural = [m for w, m in natural if w][:8]
        if not natural:
            continue
        for cp, pv in X.look(b, len(natural), SECONDS * 2, natural):
            lost = C.win_chance(best[0][0]) - C.win_chance(cp)
            if lost < 13:
                continue
            m = pv[0]
            kind, sure, line, _ = X.verdict(b, m, seconds=0.2)       # looked at again, more carefully
            if sure < 12 or not line:
                continue
            item = {"moves": moves, "bad": b.san(m), "words": C.spoken(b, m), "lost": sure * (1 + 0.3 * _tempting(b, m)), "why": X.punished(b, m, line)}
            (slips if b.turn == white else traps).append(item)
    for found in (traps, slips):
        found.sort(key=lambda t: -t["lost"])
    return traps, slips


def _spread(items, many):
    """The best ones, not all from the same position or with the same words."""
    out = []
    for t in items:
        if not any(t["moves"] == o["moves"] or t["bad"] == o["bad"] for o in out):
            out.append(t)
        if len(out) >= many:
            break
    return out


def _trap_line(t, white):
    """The trap as moves to play: up to the mistake, and then the punishment."""
    b = board_of(t["moves"]); moves = list(t["moves"]) + [t["bad"]]
    b.push_san(t["bad"])
    for i in range(7):
        got = X.look(b, 1, 0.3 if i < 3 else 0.15)
        if not got:
            break
        moves.append(b.san(got[0][1][0])); b.push(got[0][1][0])
        if b.is_game_over() or (i >= 2 and b.turn != white and not b.is_check() and X.material(b, white) - X.material(board_of(t["moves"]), white) >= 2):
            break
    while (len(moves) % 2 == 1) != white:
        moves.pop()
    return moves if len(moves) > len(t["moves"]) + 1 else None


def overview(opening, white, main):
    """Idea, both plans and warnings: by hand when there are words for this opening, else from the position after the main line."""
    got, n = N.notes_for(opening.moves)
    b = board_of(main)
    if got and (n == len(opening.moves) or n >= 5):
        return {"idea": got[0], "white": got[1], "black": got[2], "watch": got[3]}
    return {"idea": _idea(opening), "white": " ".join(X.plans(b, True)), "black": " ".join(X.plans(b, False)), "watch": ""}


def _idea(opening):
    """What the last move of the opening does, and what the engine thinks of it."""
    b = board_of(opening.moves[:-1]); m = b.parse_san(opening.moves[-1])
    text = f"{X.side(b.turn)} plays {C.spoken(b, m)}. " + " ".join(X.reasons(b, m, 2))
    b.push(m)
    got = X.look(b, 1, 0.3)
    cp = (got[0][0] if got else 0) * (1 if b.turn else -1)
    return text + f" {X.standing(cp)}."


def make(opening, white, progress=None, stop=lambda: False):
    """The whole course. progress(course) is called as soon as the first line is there, and again after each part."""
    extra, shortest, many, n_traps, n_slips = SIZE["advanced"]
    base, known = len(opening.moves), {}
    hand = [(n, m.split(), lv) for n, m, lv in N.LINES.get(opening.name, [])] if white == opening.by_white else []
    course = {"key": key_of(opening, white), "name": opening.name, "eco": opening.eco, "moves": list(opening.moves), "white": white, "lines": [], "mistakes": [], "ready": False}
    tell = lambda: progress and progress(course)

    def line(name, sans, start=0, trap=False, level=0):
        course["lines"].append({"name": name, "steps": _steps(sans, known), "start": start, "trap": trap, "level": level, "hand": bool(hand) and level > 0})
        return course["lines"][-1]
    main = hand[0][1] if hand else _grow(opening.moves, max(SIZE["beginner"][1], base + SIZE["beginner"][0]), white)
    course["about"] = overview(opening, white, main)
    line(hand[0][0] if hand else "Main line", main, level=1)
    tell()
    if not hand:                                                     # he can start with the short main line while the long one is made
        main = _grow(main, max(shortest, base + extra), white)
        course["lines"][0]["steps"] = _steps(main, known)
    all_lines = [main]
    for name, sans, level in hand[1:]:
        line(name, sans, _common(main, sans), name.startswith("Trap"), level)
        all_lines.append(sans); tell()
    if not hand:
        for at, moves in _branches(main, opening, white, many - 1):
            if stop():
                return course
            sans = _grow(moves, max(len(moves) + 4, len(main) - 2), white)
            if len(sans) <= at + 1:
                continue
            title = _title(sans, opening, at)
            if any(l["name"] == title for l in course["lines"]):
                b = board_of(moves[:-1])
                title += f", with {C.spoken(b, b.parse_san(moves[-1]))}"
            line(title, sans, at)
            all_lines.append(sans); tell()
    traps, slips = _errors(all_lines[:4], white, base, stop)
    for t in _spread(traps, n_traps):
        if stop():
            return course
        sans = _trap_line(t, white)
        n = len(t["moves"])
        if sans and not any([s[0] for s in l["steps"]][:n + 1] == sans[:n + 1] for l in course["lines"]):
            new = line(f"Trap: {t['words']}", sans, n, True)
            new["steps"][n][1:] = [f"This natural move is a mistake. {t['why']}", ""]
            tell()
    course["mistakes"] = [{"after": C._moves_text(board_of(t["moves"])) if t["moves"] else "", "at": " ".join(t["moves"]), "bad": t["bad"], "words": t["words"], "why": t["why"]} for t in _spread(slips, n_slips)]
    course["ready"] = True
    tell()
    return course


def for_level(course, level):
    """The same course for a beginner: fewer and shorter lines and no threats. Advanced = everything."""
    level = level if level in LEVELS else "beginner"
    extra, shortest, many, n_traps, n_slips = SIZE[level]
    most, lines, traps = max(shortest, len(course["moves"]) + extra), 0, 0
    out = dict(course, lines=[], mistakes=course["mistakes"][:n_slips], level=level)
    for l in course["lines"]:
        if l["level"] > LEVELS.index(level) + 1 or (traps >= n_traps if l["trap"] else lines >= many):
            continue
        steps = l["steps"] if l["trap"] or l["hand"] else _cut(l["steps"], max(most, l["start"] + 5), course["white"])
        if level == "beginner":
            steps = [[s, w, ""] for s, w, _ in steps]
        out["lines"].append(dict(l, steps=steps))
        traps, lines = traps + bool(l["trap"]), lines + (not l["trap"])
    return out


def _cut(steps, most, white):
    """A shorter line that still ends after the learner's move, not in the middle of an exchange."""
    n = min(most, len(steps))
    while n < len(steps) and ((n % 2 == 1) != white or "x" in steps[n - 1][0] or "x" in steps[n][0] or "+" in steps[n - 1][0]):
        n += 1
    return steps[:n]


def _common(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


@functools.lru_cache(maxsize=1)
def _shipped():
    try:
        with open(SHIPPED, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def load(key):
    try:
        with open(os.path.join(FOLDER, key + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return _shipped().get(key)


def _keep(course):
    os.makedirs(FOLDER, exist_ok=True)
    path = os.path.join(FOLDER, course["key"] + ".json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(course, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def get(opening, white):
    """The course: ready-made, from the disk, or made now. Returns when the first line is there; the rest is made in the background."""
    key = key_of(opening, white)
    done = load(key)
    if done:
        return done
    with _lock:
        job = _building.get(key)
        if job is None or job["failed"]:
            job = _building[key] = {"course": None, "first": threading.Event(), "failed": ""}

            def progress(course):
                job["course"] = copy.deepcopy(course)
                job["first"].set()
                C.version[0] += 1                                    # the board window shows the new lines

            def run():
                t = time.time()
                try:
                    course = make(opening, white, progress)
                    _keep(course)
                    log_action("CHESS_COURSE", f"{opening.name}: {len(course['lines'])} lines, {len(course['mistakes'])} mistakes, {time.time() - t:.0f}s")
                    _building.pop(key, None)
                except Exception as e:
                    job["failed"] = str(e) or type(e).__name__
                    log_action("CHESS_COURSE_FAILED", f"{opening.name}: {e!r}")
                finally:
                    job["first"].set()
            threading.Thread(target=run, daemon=True, name="chess-course").start()
    job["first"].wait(120)
    if not job["course"]:
        raise C.ToolError(f"The lesson could not be made: {job['failed'] or 'it took too long'}.")
    return job["course"]


def by_key(key):
    """A course that is ready or being made right now."""
    job = _building.get(key)
    return (job or {}).get("course") or load(key)
