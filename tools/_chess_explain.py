"""Why is this a good move? Words made from the position itself (python-chess) and from Stockfish, never from a guess:
every sentence here is only said when it is true on the board."""
import chess, chess.engine
from tools import chess_tools as C

VAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
NAME = C.NAME
CENTRE = [chess.E4, chess.D4, chess.E5, chess.D5]
sq = chess.square_name


def cap(s):
    return s[:1].upper() + s[1:]


def side(color):
    return "White" if color else "Black"


def _and(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def look(board, n=1, seconds=0.15, only=None):
    """Stockfish at full strength: [(centipawns for the side to move, [moves])], best first."""
    legal = board.legal_moves.count()
    if not legal:
        return []
    extra = {"root_moves": list(only)} if only else {}
    with C._lock:
        C.engine().configure({"UCI_LimitStrength": False})
        infos = C.engine().analyse(board, chess.engine.Limit(time=seconds), multipv=min(n, len(extra.get("root_moves", [])) or legal), **extra)
    return [(i["score"].pov(board.turn).score(mate_score=10000), i["pv"]) for i in infos if i.get("pv")]


def material(board, color):
    return sum(VAL[p.piece_type] * (1 if p.color == color else -1) for p in board.piece_map().values() if p.piece_type != chess.KING)


def see(board, square, by):
    """What 'by' wins (in points) by taking on this square, when both sides take back as long as it pays."""
    victim = board.piece_at(square)
    if victim is None or victim.color == by:
        return 0
    b = board.copy(stack=False); b.turn = by; b.ep_square = None
    for a in sorted(b.attackers(by, square), key=lambda a: VAL[b.piece_type_at(a)]):
        last = b.piece_type_at(a) == chess.PAWN and chess.square_rank(square) in (0, 7)
        m = chess.Move(a, square, chess.QUEEN if last else None)
        if victim.piece_type == chess.KING or not b.is_legal(m):
            continue
        b.push(m)
        return max(0, VAL[victim.piece_type] - see(b, square, not by))
    return 0


def balance(board, move):
    """Points a move wins or loses on the square it goes to (a protected queen that is taken by a pawn: -8)."""
    after = board.copy(stack=False); after.push(move)
    victim = 1 if board.is_en_passant(move) else VAL[board.piece_type_at(move.to_square)] if board.piece_at(move.to_square) else 0
    return victim - see(after, move.to_square, not board.turn)


def _pins(board, color, square):
    """What the long-range piece on 'square' pins: [(pinned square, square behind)]."""
    p, out = board.piece_at(square), []
    if not p or p.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return out
    for t in board.attacks(square):
        v = board.piece_at(t)
        if not v or v.color == color or v.piece_type in (chess.PAWN, chess.KING, chess.QUEEN):
            continue
        b = board.copy(stack=False); b.remove_piece_at(t)
        for t2 in b.attacks(square) - board.attacks(square):
            w = b.piece_at(t2)
            if w and w.color != color and w.piece_type in (chess.KING, chess.QUEEN) and VAL[w.piece_type] > VAL[p.piece_type]:
                out.append((t, t2))
    return out


def reasons(board, move, most=3):
    """Short true sentences about a move, the most important first."""
    me, it = board.turn, board.piece_at(move.from_square)
    if it is None:
        return []
    kind, to, frm = it.piece_type, move.to_square, move.from_square
    after = board.copy(); after.push(move)
    victim = board.piece_at(to) or (chess.Piece(chess.PAWN, not me) if board.is_en_passant(move) else None)
    out = []
    if after.is_checkmate():
        return ["Checkmate."]
    if board.is_castling(move):
        out.append("The king goes to safety and the rook joins the game.")
    taken_back = bool(board.move_stack) and victim and board.peek().to_square == to and _was_capture(board)
    if victim:
        v, n = VAL[victim.piece_type], NAME[victim.piece_type]
        guarded, net = bool(after.attackers(not me, to)), balance(board, move)
        if taken_back:
            out.append("Takes back.")
        elif not guarded:
            out.append(f"Takes a {n} that nobody protects.")
        elif net <= -2:
            out.append(f"Gives up the {NAME[kind]} for a {n}: a sacrifice.")
        elif net >= 1 and v <= VAL[kind]:
            out.append(f"Takes a {n}, and taking back does not help.")
        elif victim.piece_type == kind:
            out.append("Trades queens." if kind == chess.QUEEN else f"Trades a {n} for a {n}." if kind != chess.PAWN else "Takes in the centre and opens lines." if chess.square_file(to) in (3, 4) else "Trades a pawn and opens a line.")
        elif v > VAL[kind]:
            out.append(f"Takes the more valuable {n}.")
        elif v == VAL[kind]:
            out.append(f"Trades the {NAME[kind]} for the {n}.")
        else:
            out.append(f"Takes the {n}.")
    if move.promotion:
        out.append(f"The pawn becomes a {NAME[move.promotion]}.")
    if after.is_check():
        flights = list(after.legal_moves)
        lost = board.has_castling_rights(not me) and flights and all(after.piece_type_at(m.from_square) == chess.KING for m in flights)
        out.append("Check, and the king has to move, so castling is gone for the rest of the game." if lost else "Check, so he has to answer it at once.")
    # what it attacks now
    hits = []
    for t in after.attacks(to):
        p = after.piece_at(t)
        if p and p.color != me and p.piece_type != chess.KING and see(after, t, me) > 0 and see(after, to, not me) <= 0:
            hits.append((VAL[p.piece_type], t, p))
    hits.sort(key=lambda h: -h[0])
    big = [h for h in hits if h[0] >= 3]
    if len(big) >= 2 or (big and after.is_check() and kind != chess.QUEEN and to in after.checkers()):
        out.append("A fork: it attacks " + _and((["the king"] if to in after.checkers() else []) + [f"the {NAME[h[2].piece_type]} on {sq(h[1])}" for h in big[:3]]) + " at the same time.")
    elif big:
        out.append(f"Attacks the {NAME[big[0][2].piece_type]} on {sq(big[0][1])}.")
    elif hits and not after.is_check():
        out.append(f"Attacks the pawn on {sq(hits[0][1])}" + (", which nobody protects." if not after.attackers(not me, hits[0][1]) else "."))
    for a, b in _pins(after, me, to):
        if (a, b) not in _pins(board, me, frm):
            out.append(f"Pins the {NAME[after.piece_type_at(a)]} on {sq(a)} to the {NAME[after.piece_type_at(b)]}.")
            break
    for s in chess.SquareSet(board.occupied_co[me]):                  # a line opened for a piece behind it
        if s in (frm, to) or board.piece_type_at(s) not in (chess.BISHOP, chess.ROOK, chess.QUEEN) or board.is_castling(move):
            continue
        new = [t for t in after.attacks(s) - board.attacks(s) if after.piece_at(t) and after.color_at(t) != me and VAL[after.piece_type_at(t)] > VAL[after.piece_type_at(s)] and after.piece_type_at(t) != chess.KING]
        if new:
            out.append(f"Opens an attack of the {NAME[after.piece_type_at(s)]} on {sq(s)} against the {NAME[after.piece_type_at(new[0])]}.")
            break
    # safety
    if not victim and kind != chess.PAWN and (board.is_check() if kind == chess.KING else see(board, frm, not me) > 0 and see(after, to, not me) <= 0):
        out.append("The king steps out of check." if kind == chess.KING else f"The {NAME[kind]} was attacked and moves to a safe square.")
    saved = [t for t in chess.SquareSet(board.occupied_co[me]) if t not in (frm, to) and board.piece_type_at(t) != chess.KING and see(board, t, not me) > 0
             and to in after.attackers(me, t) and see(after, t, not me) <= 0]
    if saved:
        saved.sort(key=lambda t: -VAL[board.piece_type_at(t)])
        out.append(f"Protects the {NAME[board.piece_type_at(saved[0])]} on {sq(saved[0])}.")
    if board.is_check() and not victim and kind != chess.KING:
        out.append("Blocks the check.")
    # development and centre
    home = chess.square_rank(frm) == (0 if me else 7)
    f, r = chess.square_file(to), chess.square_rank(to)
    if kind == chess.PAWN and not victim:
        if to in CENTRE:
            out.append("Takes space in the centre.")
        elif f in (2, 5) and r in (3, 4):
            out.append("Fights for the centre from the side.")
        elif f in (1, 6) and r == (2 if me else 5) and board.piece_at(chess.square(5 if f == 6 else 2, 0 if me else 7)) == chess.Piece(chess.BISHOP, me):
            out.append(f"Makes room for the bishop on {sq(chess.square(f, 1 if me else 6))}.")
        elif any(after.piece_at(t) == chess.Piece(chess.PAWN, me) and t in CENTRE for t in after.attacks(to)):
            out.append("Supports the pawn in the centre.")
        elif any(t in CENTRE for t in after.attacks(to)):
            out.append(f"Controls {_and(sq(t) for t in after.attacks(to) if t in CENTRE)}.")
        for s in chess.SquareSet(board.occupied_co[me]):
            if board.piece_type_at(s) == chess.BISHOP and chess.square_rank(s) == (0 if me else 7) and not (board.attacks(s) & ~chess.SquareSet(board.occupied_co[me])) \
                    and (after.attacks(s) & ~chess.SquareSet(after.occupied_co[me])):
                out.append("Opens the way for the bishop.")
                break
    if kind in (chess.KNIGHT, chess.BISHOP) and home and not victim:
        weak = chess.F7 if me else chess.F2
        if kind == chess.BISHOP and to in (chess.B2, chess.G2, chess.B7, chess.G7):
            out.append("The bishop looks down the long diagonal.")
        elif kind == chess.BISHOP and weak in _ray(after, to):
            out.append(f"Develops the bishop and aims at {sq(weak)}, the weakest point near the king.")
        else:
            eyes = [sq(t) for t in after.attacks(to) if t in CENTRE]
            out.append(f"Develops the {NAME[kind]}" + (f" and controls {_and(eyes[:2])}." if eyes else "."))
    if kind in (chess.ROOK, chess.QUEEN) and not victim and f != chess.square_file(frm) and not board.is_castling(move):
        pawns = [p for p in chess.SquareSet(chess.BB_FILES[f]) if after.piece_type_at(p) == chess.PAWN]
        if not pawns:
            out.append(f"The {NAME[kind]} takes the open {chess.FILE_NAMES[f]} file.")
        elif all(after.color_at(p) != me for p in pawns):
            out.append(f"The {NAME[kind]} looks down the half-open {chess.FILE_NAMES[f]} file.")
    if not board.is_castling(move) and _can_castle_soon(after, me) and not _can_castle_soon(board, me):
        out.append("Now castling is possible.")
    king = after.king(not me)
    if kind == chess.PAWN and not victim and len(board.move_stack) > 10 and king is not None and f in (0, 1, 2, 5, 6, 7) and (f > 3) == (chess.square_file(king) > 3) \
            and (r >= 3 if me else r <= 4) and not (_castled(after, me) and (chess.square_file(after.king(me)) > 3) == (f > 3)):
        out.append("Starts a pawn attack on the side of the king.")
    if not out:
        eyes = [sq(t) for t in after.attacks(to) if t in CENTRE]
        out.append(f"Controls {_and(eyes[:2])}." if eyes else f"A quiet move with the {NAME[kind]}.")
    return list(dict.fromkeys(out))[:most]


def _was_capture(board):
    b = board.copy()
    m = b.pop()
    return b.is_capture(m)


def _ray(board, square):
    """Squares the bishop looks at, also through one's own or his pieces."""
    b = chess.Board(None); b.set_piece_at(square, board.piece_at(square))
    return b.attacks(square)


def _can_castle_soon(board, color):
    """Nothing stands between king and rook on a side where he may still castle."""
    rank = 0 if color else 7
    for has, files in ((board.has_kingside_castling_rights(color), (5, 6)), (board.has_queenside_castling_rights(color), (1, 2, 3))):
        if has and not any(board.piece_at(chess.square(f, rank)) for f in files):
            return True
    return False


def threat(board, seconds=0.1):
    """What the side that just moved would do if it could move again: (move, words) or None. Only real threats."""
    if board.is_check() or board.is_game_over():
        return None
    b = board.copy(stack=False); b.turn = not b.turn; b.ep_square = None
    if not b.is_valid() or not b.legal_moves.count():
        return None
    got, now = look(b, 1, seconds), look(board, 1, seconds)
    if not got or not now:
        return None
    cp, pv = got[0]
    if cp >= 9900:
        n = 10000 - cp
        return pv[0], f"{C.spoken(b, pv[0])}" + ("" if n <= 1 else f", with checkmate in {n}")
    gain = _gain(b, pv)
    if cp - (-now[0][0]) >= 150 and gain >= 1:
        return pv[0], C.spoken(b, pv[0]) + (f", winning {_worth(gain)}")
    return None


def _gain(board, pv, plies=5):
    """Material won by the side to move when the best moves are played (counted at a quiet moment)."""
    me, b, start, out = board.turn, board.copy(stack=False), material(board, board.turn), 0
    for i, m in enumerate(pv[:plies + 2]):
        noisy = b.is_capture(m) or m.promotion
        if i and not noisy and b.turn != me:
            return material(b, me) - start
        b.push(m)
        out = material(b, me) - start
    return out


def _worth(points):
    return "the queen" if points in (8, 9) else "a piece" if points == 3 else "a pawn" if points == 1 else "material"


def meets(board, move, danger):
    """True when the threat (a move of the other side) does not work any more after this move."""
    after = board.copy(stack=False); after.push(move)
    if danger not in after.legal_moves:
        return True
    b = after.copy(stack=False); b.push(danger)
    return not b.is_checkmate() and balance(after, danger) <= 0


def why(board, move, seconds=0.0):
    """One or two sentences about a move. seconds > 0: also looks for the threat it makes."""
    parts = reasons(board, move, 2)
    if seconds:
        after = board.copy(); after.push(move)
        t = threat(after, seconds)
        if t and not any("sacrifice" in p for p in parts):
            parts.append(f"The threat is {t[1]}.")
    return " ".join(parts)


def verdict(board, move, best=None, seconds=0.25):
    """(kind of mistake or '', percent of winning chance lost, the punishing line, best move) for any legal move."""
    best = best or look(board, 1, seconds)
    after = board.copy(); after.push(move)
    if after.is_checkmate():
        return "", 0.0, [], move
    reply = look(after, 1, seconds)
    mine = -reply[0][0] if reply else 0
    top = max(best[0][0], mine)
    lost = max(0.0, C.win_chance(top) - C.win_chance(mine))
    if move == best[0][1][0]:
        lost = 0.0
    kind = "blunder" if lost >= 30 else "mistake" if lost >= 18 else "inaccuracy" if lost >= 9 else ""
    return kind, lost, reply[0][1] if reply else [], best[0][1][0]


def punished(board, move, line):
    """Why a bad move is bad, from the line that punishes it: 'because knight takes ... wins a piece'."""
    if not line:
        return ""
    after = board.copy(); after.push(move)
    got = look(after, 1, 0.1)
    mate = got and got[0][0] >= 9900
    won = _gain(after, line)
    words = C.spoken(after, line[0])
    if mate:
        return f"{cap(words)} leads to checkmate."
    if won >= 1:
        return f"{cap(words)} wins {_worth(won)}."
    return f"The answer {words} is strong. " + " ".join(reasons(after, line[0], 1))


# ---------------------------------------------------------------- the whole position
def _home(board, color):
    rank, out = (0 if color else 7), []
    for f, k in ((1, chess.KNIGHT), (2, chess.BISHOP), (5, chess.BISHOP), (6, chess.KNIGHT)):
        s = chess.square(f, rank)
        if board.piece_at(s) == chess.Piece(k, color):
            out.append(f"the {NAME[k]} on {sq(s)}")
    return out


def _castled(board, color):
    k = board.king(color)
    return k is not None and chess.square_rank(k) == (0 if color else 7) and chess.square_file(k) in (1, 2, 6, 7) and not board.has_castling_rights(color)


def _pawns(board, color):
    return {sq(s) for s in board.pieces(chess.PAWN, color)}


def plans(board, color):
    """Two to four sentences: what this side should do now. Only from what stands on the board."""
    out, w, b = [], _pawns(board, chess.WHITE), _pawns(board, chess.BLACK)
    me, his = (w, b) if color else (b, w)
    home, theirs = _home(board, color), _home(board, not color)
    diff = material(board, color)
    queens = bool(board.pieces(chess.QUEEN, color)) and bool(board.pieces(chess.QUEEN, not color))
    if len(theirs) - len(home) >= 2 and queens:
        out.append(f"{side(color)} is ahead in development: open lines and attack before {side(not color)} is ready" + (", even with less material." if diff < 0 else "."))
    if home:
        out.append(f"Bring out {_and(home[:3])}.")
    if board.has_castling_rights(color) and not _castled(board, color):
        out.append("Castle soon.")
    if {"d4", "e5"} <= w and {"d5", "e6"} <= b:
        out.append("The centre is closed: White is stronger on the king side, so play there." if color else "The centre is closed: attack the pawn chain with c5, and later f6." if "c5" not in b else "Keep up the pressure on d4, and later break with f6.")
    elif {"e4", "d5"} <= w and {"e5", "d6"} <= b:
        out.append("The centre is closed: push on the queen side with c5." if color else "The centre is closed: attack on the king side with f5.")
    for own, isolated_side in ((True, me), (False, his)):
        d = next((s for s in isolated_side if s[0] == "d"), None)
        if d and not any(s[0] in "ce" for s in isolated_side) and any(s[0] in "ce" for s in (his if own else me)):
            out.append(f"The own pawn on {d} stands alone: keep the pieces on and use the open lines around it." if own else
                       f"The pawn on {d} stands alone: put a piece in front of it and trade pieces.")
            break
    files = [f for f in "cde" if not any(s[0] == f for s in w | b)]
    if files and board.pieces(chess.ROOK, color) and not home[2:]:
        out.append(f"Put a rook on the open {files[-1]} file.")
    if _castled(board, color) and _castled(board, not color) and (chess.square_file(board.king(color)) < 4) != (chess.square_file(board.king(not color)) < 4):
        out.append("The kings are on different sides: push pawns at the other king, quickly.")
    if diff >= 3:
        out.append(f"{side(color)} has more material: trade pieces.")
    elif diff <= -3:
        out.append(f"{side(color)} has less material: avoid trades and look for an attack.")
    elif diff >= 1 and len(home) <= 1:
        out.append(f"{side(color)} is a pawn up: trades help.")
    if not out:
        out.append("Improve the worst piece, and look for a pawn break that opens a line for the rooks.")
    return out[:4]


def standing(cp_white):
    if abs(cp_white) >= 9000:
        return f"{side(cp_white > 0)} has a forced checkmate"
    a = abs(cp_white)
    who = side(cp_white > 0)
    return "The position is about equal" if a < 35 else f"{who} is a little better" if a < 90 else f"{who} is clearly better" if a < 250 else f"{who} is winning"


def report(board, me=None, seconds=1.2):
    """The position explained: who is better, what is threatened, the best moves with their reasons, and both plans."""
    if board.is_game_over():
        return "The game is over." + C._over(board)
    top = look(board, 3, seconds)
    cp = top[0][0] * (1 if board.turn else -1)
    mat = material(board, chess.WHITE)
    lines = [f"{side(board.turn)} to move. {standing(cp)} ({cp / 100:+.1f})." if abs(cp) < 9000 else f"{side(board.turn)} to move. {standing(cp)}."]
    if mat:
        lines[0] += f" {side(mat > 0)} has {abs(mat)} point{'s' if abs(mat) != 1 else ''} more material."
    t = threat(board, 0.25)
    if t:
        lines.append(f"Watch out: {side(not board.turn)} threatens {t[1]}.")
    best = top[0][0]
    for i, (score, pv) in enumerate(top):
        gap = C.win_chance(best) - C.win_chance(score)
        if i and gap >= 18:
            lines.append("Everything else is much weaker, so this move matters." if i == 1 else "Other moves are much weaker.")
            break
        head = "Best" if i == 0 else "Nearly as good" if gap < 4 else "Also possible"
        lines.append(f"{head}: {board.san(pv[0])}, {C.spoken(board, pv[0])}. {why(board, pv[0], 0.15 if i == 0 else 0)} Line: {board.variation_san(pv[:5])}.")
    for color in ((me, not me) if me is not None else (board.turn, not board.turn)):
        lines.append(f"Plan for {side(color)}: " + " ".join(plans(board, color)))
    return "\n".join(lines)


def about_move(board, move, seconds=0.5):
    """'Why is this move good or bad?' answered from the position before it."""
    kind, lost, line, best = verdict(board, move, seconds=seconds)
    words = f"{board.san(move)}, {C.spoken(board, move)}: "
    if not kind:
        return words + ("the best move. " if move == best else "a good move. ") + why(board, move, 0.2)
    return (words + f"{'an' if kind[0] == 'i' else 'a'} {kind}, it costs about {lost:.0f} percent of the winning chances. {punished(board, move, line)} "
            f"Better was {board.san(best)}, {C.spoken(board, best)}. {why(board, best, 0.2)}")
