"""Chess: Jarvis plays and analyses with Stockfish (engines\\stockfish.exe).
The game is saved in data\\chess_game.json, so it survives a restart. Moves can be spoken:
"e4", "knight f3", "knight to f3", "bishop takes c6", "castle kingside", "pawn takes d5", "e7 e8 queen".

The LIVE board (tools\\_chess_live.py + ui\\chess_board.html) is a window where he drags pieces with the mouse;
Jarvis answers on his own and says his move. Voice moves and board moves change the same saved game.
Levels go from beginner (about 400) to full strength; the coach says when a move was a mistake."""
import json, math, os, random, re, threading, time
import chess, chess.engine, chess.pgn, chess.svg
from core.config import ROOT
from core.tool_registry import tool, ToolError

ENGINE_PATH = os.path.join(ROOT, "engines", "stockfish.exe")
GAME_FILE = os.path.join(ROOT, "data", "chess_game.json")
BOARD_FILE = os.path.join(ROOT, "workspace", "chess_board.svg")
_engine = None
_lock = threading.Lock()              # the engine: one search at a time
game_lock = threading.RLock()         # the saved game: one change at a time (board window + voice)
thinking = threading.Event()          # set while Jarvis is choosing his move
version = [0]                         # goes up on every change, so the board window knows when to redraw
PIECE = {"knight": "N", "night": "N", "horse": "N", "bishop": "B", "rook": "R", "castle": "R", "queen": "Q", "king": "K",
         "pawn": ""}
NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen",
        chess.KING: "king"}
LEVELS = [("Beginner", 400), ("Novice", 700), ("Casual", 1000), ("Club", 1400), ("Strong", 1800), ("Expert", 2200),
          ("Master", 2600), ("Full strength", None)]

# ---------------------------------------------------------------- engine and saved game
ENGINE_URL = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip"
ENGINE_SHA = "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"


def get_engine():
    """First chess game on this PC: download Stockfish (free, about 80 MB) from its official page. The file is checked."""
    import hashlib, io, zipfile
    import requests
    from core import events
    events.notify("system", "I am getting my chess engine, sir. It takes a minute, only this once.", "Jarvis")
    try:
        r = requests.get(ENGINE_URL, timeout=300)
        r.raise_for_status()
    except requests.RequestException as e:
        raise ToolError(f"The chess engine could not be downloaded ({type(e).__name__}). Check the internet and try again.") from None
    if hashlib.sha256(r.content).hexdigest() != ENGINE_SHA:
        raise ToolError("The downloaded chess engine is not the file it should be, so I did not use it.")
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        exe = max((i for i in z.infolist() if i.filename.lower().endswith(".exe")), key=lambda i: i.file_size)
        os.makedirs(os.path.dirname(ENGINE_PATH), exist_ok=True)
        with open(ENGINE_PATH + ".new", "wb") as f:
            f.write(z.read(exe))
    os.replace(ENGINE_PATH + ".new", ENGINE_PATH)


def engine():
    global _engine
    if _engine is not None and _engine.protocol.returncode.done():
        _engine = None                               # it crashed or was ended: start a new one
    if _engine is None:
        if not os.path.isfile(ENGINE_PATH):
            get_engine()
        _engine = chess.engine.SimpleEngine.popen_uci(ENGINE_PATH, timeout=30)      # 10 s was too short on a busy PC
        _engine.configure({"Threads": max(1, (os.cpu_count() or 4) // 2), "Hash": 256})
    return _engine


_file_lock = threading.Lock()                        # reading and replacing the file never meet: Windows refuses that


def _read():
    for i in range(20):
        try:
            with _file_lock, open(GAME_FILE, encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:                      # another program has it for a moment: that is not "no game" (the board window lost its premoves)
            if i == 19:
                raise
            time.sleep(0.02)


def _load():
    try:
        g = _read()
        board = chess.Board(g.get("start", chess.STARTING_FEN))
        for m in g["moves"]:
            board.push_uci(m)
        return board, g
    except (OSError, ValueError, KeyError):
        return None, None


def _save(board, g):
    g["moves"] = [m.uci() for m in board.move_stack]
    os.makedirs(os.path.dirname(GAME_FILE), exist_ok=True)
    tmp = GAME_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(g, f)
    for i in range(20):
        try:
            with _file_lock:
                os.replace(tmp, GAME_FILE)
            break
        except PermissionError:                   # a virus scanner looks at it, for example
            if i == 19:
                raise
            time.sleep(0.02)
    version[0] += 1
    if board.move_stack and (board.is_game_over() or g.get("result")):
        _keep_finished(board, g)


def _finished_file():
    return os.path.join(os.path.dirname(GAME_FILE), "chess_last_game.json")


def _keep_finished(board, g):
    """The last finished game is kept on its own: taking moves back or a new game must not lose how it ended."""
    try:
        o = board.outcome()
        he = "black" if g["jarvis"] == "white" else "white"
        if o is None:
            won, how = "jarvis", "you resigned"
        else:
            won = "draw" if o.winner is None else "him" if (o.winner == chess.WHITE) == (he == "white") else "jarvis"
            how = o.termination.name.lower().replace("_", " ")
        d = {"moves": g["moves"], "start": g.get("start", chess.STARTING_FEN), "jarvis": g["jarvis"], "elo": g.get("elo"),
             "won": won, "how": how, "at": time.time()}
        with open(_finished_file() + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(_finished_file() + ".tmp", _finished_file())
    except Exception as e:
        print("   [the finished chess game could not be kept]", str(e)[:100])


def last_game():
    """(board, saved details) of the last finished game, or (None, None)."""
    try:
        with open(_finished_file(), encoding="utf-8") as f:
            d = json.load(f)
        b = chess.Board(d["start"])
        for m in d["moves"]:
            b.push_uci(m)
        return b, d
    except (OSError, ValueError, KeyError):
        return None, None


def last_game_note(hours=3):
    """For the brain: how the last game ended, while it is still fresh."""
    b, d = last_game()
    if b is None or time.time() - d["at"] > hours * 3600:
        return ""
    who = {"jarvis": "YOU (Jarvis) won", "him": "HE won", "draw": "it was a draw"}[d["won"]]
    return (f"\nLAST FINISHED CHESS GAME ({int((time.time() - d['at']) / 60)} minutes ago, level {level_name(d['elo'])}): "
            f"{who} by {d['how']} after {(len(b.move_stack) + 1) // 2} moves. That game is OVER: when he talks about how it "
            "went, talk about this result. For his mistakes use chess_review; to practise them, chess_practice.")


_known = []                          # positions read from a real board: the brain may ask about these again


def know(board):
    _known.append(board.board_fen())
    del _known[:-60]


def no_position():
    """True when Jarvis's own board has no running game to give a move for. (25 Dec: the last game was over, and the brain made up a move, and then a whole position.)"""
    board, g = _load()
    return board is None or (board.is_game_over() and not g.get("lesson"))


def instead(screen=None):
    """For the tools that talk about 'this position': the chess.com board in a browser, or the honest sentence. '' = use the live board.
    screen: he means the game on his screen, not the live board."""
    from core import events
    if screen is None:
        screen = bool(ON_SCREEN.search(events.task_text or ""))
    if not no_position() and not screen:
        return ""
    from tools import chess_site
    try:
        return chess_site.chess_read_site_board()
    except ToolError as e:
        if screen and not no_position() and str(e) == chess_site.NOT_SEEN:
            return ""                                    # "my screen" is Jarvis's own board
        return "TELL HIM THIS and name no move: " + str(e)


ON_SCREEN = re.compile(r"(?i)\b(?:my|the|this) screen\b|\bbot\b|\bchess ?\.? ?com\b|شاشت|الشاشة|البوت")


def _made_up(position):
    """A position (FEN) that the brain invented: he never wrote it, and no real board showed it."""
    from core import brain, events
    text, asked = (position or "").strip(), events.task_text or ""
    if not asked:
        return False                                 # not asked by the brain
    try:
        fen = chess.Board(text).board_fen()
    except ValueError:                               # moves: fine, unless they were guessed from a screenshot in this request
        return bool(events.looked_at) and events.looked_at == asked and text not in asked
    wrote = asked + "\n" + "\n".join(str(m.get("content")) for m in brain.history if m.get("role") == "user")
    if fen in wrote or fen in _known or fen == chess.Board().board_fen():
        return False
    for b in (_load()[0], last_game()[0]):
        while b is not None:
            if b.board_fen() == fen:
                return False
            if not b.move_stack:
                break
            b.pop()
    return True


def _game():
    board, g = _load()
    if board is None:
        raise ToolError("There is no chess game going. Start one with chess_new_game.")
    return board, g


def level_name(elo):
    for name, e in LEVELS:
        if e == elo:
            return name
    return f"about {int(elo)} Elo" if elo else "Full strength"


def _sans(board):
    b, out = chess.Board(_start(board)), []
    for m in board.move_stack:
        out.append(b.san(m)); b.push(m)
    return out


def opening_name(board):
    """The name of the opening played so far ('' if none is known)."""
    from tools import _openings
    if _start(board) != chess.STARTING_FEN:
        return ""
    o = _openings.name_of(_sans(board)[:36])
    return o.name if o else ""


def book_moves(board):
    """The moves the book of openings knows in this position (as SAN)."""
    from tools import _openings
    return list(_openings.children(_sans(board))) if _start(board) == chess.STARTING_FEN and len(board.move_stack) < 36 else []


# ---------------------------------------------------------------- words
def spoken(board, move):
    """'Knight takes on f6, check' - a move as it is said out loud. board = position BEFORE the move."""
    if board.is_castling(move):
        text = "castles " + ("kingside" if board.is_kingside_castling(move) else "queenside")
    else:
        piece = board.piece_at(move.from_square)
        to = chess.square_name(move.to_square)
        name = NAME[piece.piece_type] if piece else "piece"
        if board.is_capture(move):
            victim = board.piece_at(move.to_square)
            text = f"{name} takes {NAME[victim.piece_type] if victim else 'pawn'} on {to}"
        else:
            text = f"{name} to {to}"
        if move.promotion:
            text += f", promotes to a {NAME[move.promotion]}"
    after = board.copy(); after.push(move)
    if after.is_checkmate():
        text += ", checkmate"
    elif after.is_check():
        text += ", check"
    return text


def parse_move(board, said):
    """A legal move from SAN, UCI or spoken words. Raises ToolError with the legal options when unclear."""
    s = said.strip()
    for attempt in (s, s.replace(" ", "")):
        try:
            return board.parse_san(attempt)
        except ValueError:
            pass
        try:
            m = chess.Move.from_uci(attempt.lower())
            if m in board.legal_moves:
                return m
        except ValueError:
            pass
    if re.fullmatch(r"[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](=?[QRBN])?[+#]?|O-O(-O)?|0-0(-0)?", s.replace(" ", "")):
        side = "White" if board.turn == chess.WHITE else "Black"
        legal = ", ".join(sorted(board.san(m) for m in board.legal_moves))
        raise ToolError(f"{s} is not a legal move right now. It is {side}'s turn. Legal moves: {legal}")
    low = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    if re.search(r"\b(castle|castles|castling|o o)\b", low):
        long_side = bool(re.search(r"\b(queen ?side|long)\b", low))
        for m in board.legal_moves:
            if board.is_castling(m) and board.is_queenside_castling(m) == long_side:
                return m
        raise ToolError("Castling that way is not legal right now.")
    found = list(re.finditer(r"\b([a-h])\s?([1-8])\b", low))
    squares = [m.group(1) + m.group(2) for m in found]
    if not squares:
        raise ToolError(f"I could not find a square in '{said}'. Say it like 'knight to f3' or 'e4'.")
    before, after = low[:found[0].start()], low[found[-1].end():]     # "knight to f3" / "e7 e8 queen"
    words = r"\b(knight|night|horse|bishop|rook|castle|queen|king|pawn)\b"
    piece_word = next(iter(re.findall(words, before)), None)
    promo_word = next(iter(re.findall(r"\b(queen|rook|bishop|knight)\b", after)), None)
    ptype = {"N": chess.KNIGHT, "B": chess.BISHOP, "R": chess.ROOK, "Q": chess.QUEEN, "K": chess.KING,
             "": chess.PAWN}[PIECE[piece_word]] if piece_word else None
    promo = chess.Piece.from_symbol(PIECE[promo_word]).piece_type if promo_word else None
    to = chess.parse_square(squares[-1])
    frm = chess.parse_square(squares[0]) if len(squares) >= 2 else None
    options = []
    for m in board.legal_moves:
        if m.to_square != to or (frm is not None and m.from_square != frm):
            continue
        if ptype is not None and board.piece_type_at(m.from_square) != ptype:
            continue
        if m.promotion and m.promotion != (promo or chess.QUEEN):    # no piece said: promote to a queen
            continue
        options.append(m)
    if len(options) == 1:
        return options[0]
    if not options:
        raise ToolError(f"'{said}' is not a legal move here. Legal moves: {_legal_list(board)}")
    raise ToolError("That could be " + " or ".join(board.san(m) for m in options) + ". Which one?")


def _legal_list(board):
    return ", ".join(sorted(board.san(m) for m in board.legal_moves))


def _score_words(score, turn=None):
    """Engine score -> 'White is better by 1.4 pawns' / 'Black mates in 3'."""
    pov = score.pov(chess.WHITE)
    if pov.is_mate():
        n = pov.mate()
        return f"{'White' if n > 0 else 'Black'} mates in {abs(n)}" if n != 0 else "checkmate"
    cp = pov.score() / 100
    if abs(cp) < 0.3:
        return f"about equal ({cp:+.2f})"
    return f"{'White' if cp > 0 else 'Black'} is better by {abs(cp):.1f} pawns ({cp:+.2f})"


def _wdl_words(info, turn=None):
    wdl = info.get("wdl")
    if not wdl:
        return ""
    w = wdl.pov(chess.WHITE)
    return f" Win/draw/loss for White: {w.wins / 10:.0f}% / {w.draws / 10:.0f}% / {w.losses / 10:.0f}%."


def _over(board):
    if not board.is_game_over():
        return ""
    o = board.outcome()
    if o.winner is None:
        return f" The game is a draw ({o.termination.name.lower().replace('_', ' ')})."
    return f" Game over: {'White' if o.winner else 'Black'} wins by {o.termination.name.lower().replace('_', ' ')}."


def _moves_text(board):
    return chess.Board(_start(board)).variation_san(board.move_stack) if board.move_stack else "(no moves yet)"


def _start(board):
    b = board.copy()
    while b.move_stack:
        b.pop()
    return b.fen()


def _draw(board, last=None):
    os.makedirs(os.path.dirname(BOARD_FILE), exist_ok=True)
    _, g = _load()
    flip = bool(g) and g.get("jarvis") == "white"         # your side at the bottom
    svg = chess.svg.board(board, lastmove=last, check=board.king(board.turn) if board.is_check() else None,
                          orientation=chess.BLACK if flip else chess.WHITE, size=520)
    with open(BOARD_FILE, "w", encoding="utf-8") as f:
        f.write(svg)
    return BOARD_FILE


# ---------------------------------------------------------------- strength and the coach
def _cp(score):
    """Engine score -> centipawns for White (a mate counts as 10000)."""
    return score.pov(chess.WHITE).score(mate_score=10000)


def win_chance(cp):
    """Centipawns -> winning chance in % for White (the curve Lichess uses)."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * max(-4000, min(4000, cp)))) - 1)


def evaluate(board, seconds=0.35):
    """(centipawns for White, best move or None) at full strength."""
    if board.is_game_over():
        o = board.outcome()
        return (0 if o.winner is None else (10000 if o.winner else -10000)), None
    with _lock:
        engine().configure({"UCI_LimitStrength": False})
        info = engine().analyse(board, chess.engine.Limit(time=seconds))
    pv = info.get("pv") or [None]
    return _cp(info["score"]), pv[0]


def _weak_move(board, elo):
    """Below 1320 Elo Stockfish cannot weaken itself enough: pick among its top moves with human-like noise."""
    depth = max(1, min(6, int(elo) // 250))
    with _lock:
        engine().configure({"UCI_LimitStrength": False})
        infos = engine().analyse(board, chess.engine.Limit(depth=depth), multipv=min(8, board.legal_moves.count()))
    moves = [(i["score"].pov(board.turn).score(mate_score=10000), i["pv"][0]) for i in infos if i.get("pv")]
    if random.random() < max(0.0, (1320 - elo) / 9000):            # now and then a plain beginner's move
        return random.choice(list(board.legal_moves))
    best = max(s for s, _ in moves)
    temp = max(25.0, 300 - elo * 0.21)                             # 400 Elo: wild; 1200: nearly always sensible
    weights = [math.exp(max(-50, (s - best) / temp)) for s, _ in moves]
    return random.choices([m for _, m in moves], weights)[0]


def _choose_move(board, g, think):
    elo = g.get("elo")
    if elo and int(elo) < 1320:
        return _weak_move(board, int(elo))
    with _lock:
        eng = engine()
        if elo:
            eng.configure({"UCI_LimitStrength": True, "UCI_Elo": max(1320, min(3190, int(elo)))})
        else:
            eng.configure({"UCI_LimitStrength": False})
        return eng.play(board, chess.engine.Limit(time=think)).move


def judge(before_cp, after_cp, user_white):
    """How good the user's move was, from the winning chances before and after it: '', inaccuracy, mistake, blunder."""
    a, b = win_chance(before_cp), win_chance(after_cp)
    lost = (a - b) if user_white else (b - a)
    if lost >= 30:
        return "blunder"
    if lost >= 18:
        return "mistake"
    if lost >= 9:
        return "inaccuracy"
    return ""


def _jarvis_moves(board, g, think):
    """Jarvis plays one move. Returns (move, SAN, spoken words, evaluation words)."""
    move = _choose_move(board, g, think)
    words, san = spoken(board, move), board.san(move)          # name it BEFORE pushing it
    board.push(move)
    cp, best = evaluate(board)
    g["eval"], g["best"] = cp, (board.san(best) if best else "")
    return move, san, words, _score_words(chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE))


def user_moves(board, g, move):
    """Push the user's move; returns (SAN, spoken words, coach note). The coach compares the chances before/after."""
    before = g.get("eval")
    best_before = g.get("best", "")
    known = book_moves(board)                     # a move of a known opening or gambit is not called a mistake (25 Dec: the Danish Gambit was)
    san, words = board.san(move), spoken(board, move)
    board.push(move)
    after, _ = evaluate(board)
    note = ""
    if before is not None and g.get("coach", True):
        verdict = "" if san in known else judge(before, after, g["jarvis"] == "black")
        if verdict and best_before and best_before != san:
            note = f"That was {'an' if verdict == 'inaccuracy' else 'a'} {verdict}. Better was {best_before}."
        elif verdict:
            note = f"That was {'an' if verdict == 'inaccuracy' else 'a'} {verdict}."
    g["eval"], g["coach_note"] = after, note
    return san, words, note


def new_game(user_color="white", elo=None, think=1.0, coach=True):
    """Start a fresh game; Jarvis moves first when he is white. Returns (board, g, text)."""
    if user_color == "random":
        user_color = random.choice(["white", "black"])
    if user_color not in ("white", "black"):
        user_color = "white"
    board = chess.Board()
    g = {"jarvis": "black" if user_color == "white" else "white", "elo": int(elo) if elo else None,
         "think": float(think or 1.0), "coach": bool(coach), "eval": 30, "best": "e4", "result": "", "said": ""}
    text = f"New game. You are {user_color}, I am {g['jarvis']}, level: {level_name(g['elo'])}."
    with game_lock:
        if g["jarvis"] == "white":
            thinking.set()
            try:
                move, san, words, _ = _jarvis_moves(board, g, g["think"])
            finally:
                thinking.clear()
            text += f" My first move: {san} ({words})."
            g["said"] = f"I play {words}."
        else:
            text += " No moves have been played yet: you move first."
        _save(board, g)
    return board, g, text + " Your move."


def jarvis_reply(board, g):
    """After the user's move: Jarvis answers (unless the game is over). Saves. Returns the sentence to say."""
    note = g.get("coach_note", "")
    if board.is_game_over():
        g["result"] = _over(board).strip()
        g["said"] = (note + " " if note else "") + _result_line(board, g)
        _save(board, g)
        return g["said"]
    thinking.set()
    try:                                  # 'thinking' stays on until his move is SAVED (the board page reads the file)
        old_opening = opening_name(board)
        jm, san, words, _ = _jarvis_moves(board, g, g.get("think", 1.0))
        parts = [note] if note else []
        parts.append(f"I play {words}.")
        name = opening_name(board).split(",")[0].replace(":", ",")
        if name and name != old_opening.split(",")[0].replace(":", ",") and name != g.get("opening_said") and len(board.move_stack) <= 12:
            parts.append(f"This is the {name}.")
            g["opening_said"] = name
        if board.is_game_over():
            g["result"] = _over(board).strip()
            parts.append(_result_line(board, g))
        g["said"] = " ".join(parts)
        _save(board, g)
        return g["said"]
    finally:
        thinking.clear()


def _result_line(board, g):
    o = board.outcome()
    if o is None:
        return ""
    if o.winner is None:
        return f"It's a draw by {o.termination.name.lower().replace('_', ' ')}. Good game, sir."
    jarvis_won = (o.winner == chess.WHITE) == (g["jarvis"] == "white")
    how = o.termination.name.lower().replace("_", " ")
    return f"Checkmate. I win this one, sir. Good game." if jarvis_won and how == "checkmate" else \
        (f"Checkmate! Well played, sir, you beat me." if how == "checkmate" else
         f"Game over by {how}: {'I win' if jarvis_won else 'you win'}.")


def _wait_thinking(seconds=30):
    end = time.time() + seconds
    while thinking.is_set() and time.time() < end:
        time.sleep(0.05)


# ---------------------------------------------------------------- tools
@tool("chess_new_game",
      "Start a chess game against the user on the LIVE board (a window opens: he drags pieces with the mouse, or "
      "says moves; Jarvis answers on his own and says his move). Be a chess nerd: name openings, plans and ideas. "
      "Only say what the result says (who moved, which move): never invent moves.",
      {"user_color": {"type": "string", "enum": ["white", "black", "random"], "description": "the user's side"},
       "elo": {"type": "integer", "description": "only if the user asks for an easier/harder opponent: 400-3190 "
                                                  "(400 beginner, 1000 casual, 1400 club, 2200 expert); leave out for full strength"},
       "think_seconds": {"type": "number", "description": "Jarvis's thinking time per move, default 1"},
       "show": {"type": "boolean", "description": "open the live board window (default true)"}},
      required=[])
def chess_new_game(user_color="white", elo=None, think_seconds=1.0, show=True):
    board, g, text = new_game(user_color, elo, think_seconds)
    _draw(board, board.peek() if board.move_stack else None)
    if show is not False:
        try:
            from tools import _chess_live
            _chess_live.open_window()
            text += " The live board is open on the screen: drag a piece to move, or tell me the move."
        except Exception as e:
            text += f" (The live board window could not open: {str(e)[:80]}.)"
    return text


@tool("chess_move",
      "Play the USER's move in Jarvis's OWN chess game (the live board); Jarvis then answers with his own move. "
      "Give the move as said: SAN like 'Nf3', or words like 'knight to f3', 'bishop takes c6', 'castle kingside'. "
      "NOT for a game on chess.com or another site: use chess_read_site_board for those.",
      {"move": {"type": "string", "description": "the user's move"}})
def chess_move(move):
    _wait_thinking()
    with game_lock:
        board, g = _game()
        if g.get("lesson"):
            return _lesson_move(board, g, move)
        if board.is_game_over():
            return "The game is already over." + _over(board) + " Start a new one with chess_new_game."
        if (board.turn == chess.WHITE) != (g["jarvis"] == "black"):
            raise ToolError("It is my turn, not yours: the saved game is out of step. Start a new game.")
        m = parse_move(board, move)
        yours_san, yours, note = user_moves(board, g, m)
        text = f"You played {yours_san} ({yours})."
        _save(board, g)
        said = jarvis_reply(board, g)
        _draw(board, board.peek())
        cp = g.get("eval", 0)
        text += " " + said + f" Engine says: {_score_words(chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE))}."
        text += f" Moves so far: {_moves_text(board)}"
        return text


def _lesson_move(board, g, move):
    from tools import chess_lessons as T
    said, more = T.play(board, g, parse_move(board, move))
    if more:
        said = T.answer(g["lesson"]["id"])
    return "LESSON. Tell him exactly this: " + said


@tool("chess_status", "The current state of Jarvis's own chess game (the live board): whose turn, the moves, "
      "the evaluation, the opening and the level. Use it before talking about the game.")
def chess_status():
    board, g = _game()
    if g.get("lesson"):
        from tools import chess_lessons as T
        return T.brain_note(board, g).strip()
    cp = g.get("eval", 0)
    side = "White" if board.turn else "Black"
    you = "white" if g["jarvis"] == "black" else "black"
    whose = "the user's" if (side.lower() == you) else "Jarvis's"
    name = opening_name(board)
    return (f"You (the user) are {you}, Jarvis is {g['jarvis']}, level {level_name(g.get('elo'))}. "
            f"{side} to move ({whose} turn). Moves: {_moves_text(board)}."
            + (f" Opening: {name}." if name else "")
            + f" Evaluation: {_score_words(chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE))}." + _over(board))


@tool("chess_analyze",
      "Engine numbers for a chess position: evaluation, win chances and the best 3 lines. For reasons, plans and 'why' use chess_explain. "
      "Uses the current game unless a FEN or a PGN / move list is given.",
      {"position": {"type": "string", "description": "optional FEN, PGN, or moves like '1. e4 e5 2. Nf3'"},
       "seconds": {"type": "number", "description": "thinking time, default 3"}},
      required=[])
def chess_analyze(position="", seconds=3.0):
    if not position:
        other = instead()
        if other:
            return other
    board = _board_from(position) if position else _game()[0]
    return analyse_text(board, seconds)


def analyse_text(board, seconds=3.0):
    with _lock:
        engine().configure({"UCI_LimitStrength": False, "UCI_ShowWDL": True})
        infos = engine().analyse(board, chess.engine.Limit(time=float(seconds or 3)), multipv=3)
    side = "White" if board.turn else "Black"
    lines = []
    for i, info in enumerate(infos, 1):
        pv = info.get("pv", [])[:8]
        lines.append(f"{i}. {board.variation_san(pv) if pv else '?'}  [{_score_words(info['score'], board.turn)}]")
    name = opening_name(board) if board.move_stack else ""
    if not infos or not infos[0].get("pv"):
        return f"{side} to move." + _over(board)
    head = (f"{side} to move." + (f" Opening: {name}." if name else "")
            + f" Evaluation: {_score_words(infos[0]['score'], board.turn)}." + _wdl_words(infos[0], board.turn))
    return head + " Best lines:\n" + "\n".join(lines) + _over(board)


@tool("chess_hint", "Tell the user the best move for them in Jarvis's own chess game (only when they ask for a hint). "
      "The live board also shows it as an arrow.")
def chess_hint():
    other = instead()
    if other:
        return other
    board, g = _game()
    if g.get("lesson"):
        from tools import chess_lessons as T
        with game_lock:
            return T.hint(board, g)[1]
    with _lock:
        engine().configure({"UCI_LimitStrength": False})
        info = engine().analyse(board, chess.engine.Limit(time=1.5))
    pv = info.get("pv")
    if not pv:
        return "There is no move to suggest." + _over(board)
    with game_lock:
        b2, g2 = _load()
        if b2 is not None and b2.fen() == board.fen():
            g2["hint"] = pv[0].uci(); _save(b2, g2)
    return f"Best move: {board.san(pv[0])} ({spoken(board, pv[0])}). Idea: {board.variation_san(pv[:5])}."


@tool("chess_undo", "Take back the user's last move (and Jarvis's answer to it) in Jarvis's own chess game.")
def chess_undo():
    _wait_thinking()
    with game_lock:
        board, g = _game()
        text = undo(board, g)
        _draw(board, board.peek() if board.move_stack else None)
        return text


def undo(board, g):
    if g.get("lesson"):
        from tools import chess_lessons as T
        return T.undo(board, g)
    if len(board.move_stack) <= (1 if g["jarvis"] == "white" else 0):
        return "There are no moves of yours to take back."
    board.pop()
    if (board.turn == chess.WHITE) != (g["jarvis"] == "black"):    # that was my answer: your move goes too
        board.pop()
    g["result"], g["coach_note"], g["hint"] = "", "", ""
    g["said"] = "Taken back."
    cp, best = evaluate(board)
    g["eval"], g["best"] = cp, (board.san(best) if best else "")
    _save(board, g)
    return f"Taken back. Moves so far: {_moves_text(board)}. Your move."


def review(board, he_white, budget=12.0):
    """[(chance lost in %, ply, verdict, his move, better move, FEN before)] worst first, and his accuracy in %."""
    moves = list(board.move_stack)
    b = chess.Board(_start(board))
    each = max(0.05, min(0.25, budget / (len(moves) + 1)))
    cp, best = evaluate(b, each)
    bad, lost_all = [], []
    for i, m in enumerate(moves):
        mine, fen, san = (b.turn == chess.WHITE) == he_white, b.fen(), b.san(m)
        better = b.san(best) if best else ""
        b.push(m)
        after, nxt = evaluate(b, each)
        if mine:
            lost = max(0.0, (win_chance(cp) - win_chance(after)) * (1 if he_white else -1))
            lost = 0.0 if m == best else lost
            lost_all.append(lost)
            verdict = judge(cp, after, he_white)
            if verdict and m != best:
                bad.append((lost, i, verdict, san, better, fen))
        cp, best = after, nxt
    # the accuracy curve Lichess publishes, averaged over his moves
    acc = [max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * x) - 3.1669)) for x in lost_all]
    return sorted(bad, key=lambda x: -x[0]), (sum(acc) / len(acc) if acc else 100.0)


def _move_no(board, ply):
    first = chess.Board(_start(board))
    n = first.fullmove_number + (ply + (0 if first.turn == chess.WHITE else 1)) // 2
    return n


@tool("chess_review", "Review his last FINISHED chess game against Jarvis: how it ended, his accuracy, and his biggest "
      "mistakes with the better move for each. For 'review my game', 'what did I do wrong', 'where did I lose'. "
      "Takes about 10 seconds.")
def chess_review():
    board, d = last_game()
    if board is None:
        raise ToolError("There is no finished game to review yet: finish a game against me first.")
    he_white = d["jarvis"] == "black"
    bad, acc = review(board, he_white)
    end = {"jarvis": "Jarvis won", "him": "he won", "draw": "draw"}[d["won"]] + f" by {d['how']}"
    text = (f"Last game: he was {'white' if he_white else 'black'}, level {level_name(d['elo'])}, {end}, "
            f"{(len(board.move_stack) + 1) // 2} moves, opening: {opening_name(board) or 'unnamed'}. "
            f"His accuracy: about {acc:.0f}%.")
    if not bad:
        return text + " No real mistakes of his were found."
    n = {v: sum(1 for x in bad if x[2] == v) for v in ("blunder", "mistake", "inaccuracy")}
    text += f" Blunders {n['blunder']}, mistakes {n['mistake']}, inaccuracies {n['inaccuracy']}. The biggest:"
    for lost, ply, verdict, san, better, fen in bad[:3]:
        text += f"\n- move {_move_no(board, ply)}: {san} was a {verdict}, better was {better} (cost {lost:.0f}% winning chance)"
    return text + "\n(Say the main lesson in a few words, then offer: 'want to try that position again?' = chess_practice.)"


@tool("chess_practice", "Put a position from his last finished game on the live board, just BEFORE one of his mistakes, so "
      "he can find the better move and play on from there. Replaces the game on the board.",
      {"which": {"type": "integer", "description": "1 = his biggest mistake (default), 2 = the second, 3 = the third"},
       "elo": {"type": "integer", "description": "Jarvis's strength from here, e.g. 1000; empty = as in that game"}}, required=[])
def chess_practice(which=1, elo=None):
    board, d = last_game()
    if board is None:
        raise ToolError("There is no finished game yet: finish a game against me first.")
    he_white = d["jarvis"] == "black"
    bad, _ = review(board, he_white)
    if not bad:
        return "He made no real mistakes in that game: nothing to practise."
    lost, ply, verdict, san, better, fen = bad[max(0, min(len(bad), int(which or 1)) - 1)]
    b = chess.Board(fen)
    cp, best = evaluate(b)
    g = {"jarvis": d["jarvis"], "elo": int(elo) if elo else d["elo"], "think": 1.0, "coach": True, "eval": cp,
         "best": b.san(best) if best else better, "result": "", "said": "Find a better move than last time, sir.", "start": fen}
    _wait_thinking()
    with game_lock:
        _save(b, g)
    from tools import _chess_live
    _chess_live.open_window()
    return (f"The position before move {_move_no(board, ply)} is on the live board; he is {'white' if he_white else 'black'} and to "
            f"move. Last time he played {san} (a {verdict}). Do NOT tell him the better move unless he asks for a hint.")


@tool("chess_show_board", "Show Jarvis's own chess game on the LIVE board window (the user can drag pieces with the "
      "mouse there; it updates by itself after every move, also voice moves).")
def chess_show_board():
    board, _ = _game()
    from tools import _chess_live
    was_open = _chess_live.window_open()
    _chess_live.open_window()
    return (("The live board was already open; I brought it up. " if was_open else "The live board is open. ")
            + f"{'White' if board.turn else 'Black'} to move. Moves: {_moves_text(board)}" + _over(board))


def _board_from(text):
    text = text.strip()
    if _made_up(text):
        raise ToolError("That position is not from him or from a board I can read: a position guessed from a picture or from memory gives wrong moves. "
                        "Name no move. Tell him to give you the moves or the FEN of the finished game, or to play on the live board.")
    try:
        return chess.Board(text)                              # a FEN
    except ValueError:
        pass
    import io
    game = chess.pgn.read_game(io.StringIO(text))
    if game is None or (not list(game.mainline_moves()) and text):
        raise ToolError("I could not read that position. Give a FEN, or moves like '1. e4 e5 2. Nf3'.")
    return game.end().board()
