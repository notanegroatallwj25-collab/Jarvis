"""The LIVE chess board: a small web server on this PC only (127.0.0.1) and a page (ui\\chess_board.html).
He drags pieces with the mouse; Jarvis answers on his own and says his move out loud. The page asks for the game
state twice a second, so voice moves ("Jarvis, knight to f3") show up on it at once.
A secret word in the address keeps other web pages on this PC from playing moves."""
import json, os, secrets, shutil, subprocess, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import chess, chess.svg
from core import config
from core.config import ROOT
from tools import chess_tools as C

PAGE = os.path.join(ROOT, "ui", "chess_board.html")
TOKEN = secrets.token_urlsafe(16)
_server, _port = None, 0
_last_poll = [0.0]
_start_lock = threading.Lock()


def _say(text):
    """Jarvis says his move (and prints it), without waiting, unless chess.speak_moves is off."""
    if not text or not config.get("chess.speak_moves", True):
        return
    try:
        from core import voice
        voice.say(text, wait=False, group="chess")         # a newer move replaces an older one still waiting
    except Exception:
        print("JARVIS:", text)


def _pieces():
    out = {}
    for sym in "PNBRQKpnbrqk":
        svg = chess.svg.piece(chess.Piece.from_symbol(sym))
        out[sym] = "data:image/svg+xml;utf8," + svg.replace("#", "%23").replace('"', "'").replace("\n", " ")
    return out


def state():
    board, g = C._load()
    if board is None:
        return {"v": C.version[0], "game": False, "levels": [[n, e] for n, e in C.LEVELS]}
    you = "black" if g["jarvis"] == "white" else "white"
    your_turn = (board.turn == chess.WHITE) == (you == "white") and not board.is_game_over()
    last = board.peek() if board.move_stack else None
    sans, b = [], chess.Board(C._start(board))
    for m in board.move_stack:
        sans.append(b.san(m)); b.push(m)
    L = g.get("lesson")
    if L:
        from tools import chess_lessons as T
        your_turn = your_turn and not L["done"] and L["mode"] != "watch"
    cp = g.get("eval", 0) or 0
    if abs(cp) >= 9000:
        mate_in = max(1, (10000 - abs(cp)))
        eval_text = ("+" if cp > 0 else "-") + f"M{mate_in}" if mate_in < 200 else ("1-0" if cp > 0 else "0-1")
    else:
        eval_text = f"{cp / 100:+.1f}"
    captured = {"white": [], "black": []}            # pieces each side has taken
    full = {"p": 8, "n": 2, "b": 2, "r": 2, "q": 1}
    for sym, n in full.items():
        for color, letter in ((chess.WHITE, sym.upper()), (chess.BLACK, sym)):
            left = len(board.pieces(chess.Piece.from_symbol(sym).piece_type, color))
            taker = "black" if color == chess.WHITE else "white"
            captured[taker] += [letter] * max(0, n - left)
    return {"v": C.version[0], "game": True, "fen": board.fen(), "you": you, "jarvis": g["jarvis"],
            "turn": "white" if board.turn else "black", "your_turn": your_turn, "thinking": C.thinking.is_set(),
            "moves": sans, "last": [chess.square_name(last.from_square), chess.square_name(last.to_square)] if last else None,
            "check": chess.square_name(board.king(board.turn)) if board.is_check() else None,
            "legal": [m.uci() for m in board.legal_moves] if your_turn else [],
            "eval": cp, "eval_text": eval_text, "win": round(C.win_chance(cp), 1),
            "opening": C.opening_name(board) if board.move_stack else "", "level": C.level_name(g.get("elo")),
            "elo": g.get("elo"), "said": g.get("said", ""), "coach": g.get("coach_note", ""),
            "hint": g.get("hint", ""), "over": board.is_game_over(), "result": g.get("result", "") or C._over(board).strip(),
            "captured": captured, "levels": [[n, e] for n, e in C.LEVELS],
            "lesson": T.view(board, g) if L else None, "arrows": T.arrows(board, g) if L else []}


def _reply_in_background(board, g):
    def run():
        try:
            time.sleep(0.15)                      # let the page show his move first
            with C.game_lock:
                said = C.jarvis_reply(board, g)
            _say(said)
        except Exception as e:
            g["said"] = f"Sorry, sir, my engine had a problem: {str(e)[:80]}"
            C._save(board, g)
    threading.Thread(target=run, daemon=True, name="chess-reply").start()


def do_move(uci, ply=None):
    """His move from the page. ply: how many moves the page had seen, so a premove can never land on another position."""
    if C.thinking.is_set():
        return {"error": "Wait for my move, sir."}
    with C.game_lock:
        board, g = C._load()
        if board is None:
            return {"error": "No game. Press New game."}
        if isinstance(ply, int) and ply != len(board.move_stack):
            return {"error": "The position has changed. Please move again."}
        if board.is_game_over():
            return {"error": "The game is over. Press New game."}
        if (board.turn == chess.WHITE) != (g["jarvis"] == "black"):
            return {"error": "It is my turn."}
        try:
            m = chess.Move.from_uci(uci)
        except ValueError:
            return {"error": "That is not a move."}
        if m not in board.legal_moves:
            return {"error": "That move is not legal."}
        if g.get("lesson"):
            return _lesson_move(board, g, m)
        C.thinking.set()                           # from now on: no second move until Jarvis has answered
        try:
            san, words, note = C.user_moves(board, g, m)
            g["hint"], g["said"] = "", ""
            C._save(board, g)
        except Exception:
            C.thinking.clear()
            raise
        _reply_in_background(board, g)
    return {"ok": True}


def _lesson_move(board, g, m):
    from tools import chess_lessons as T
    try:
        said, more = T.play(board, g, m)
    except C.ToolError as e:
        return {"error": str(e)}
    if more:
        C.thinking.set()
        T.answer_soon(g["lesson"]["id"])
    else:
        _say(said)
    return {"ok": True}


def do_lesson(body):
    """The lesson buttons of the page. A new opening is made in the background: the page shows that he is busy."""
    from tools import chess_lessons as T, _opening_notes as N, _openings as B
    what = str(body.get("action", ""))
    white = {"white": True, "black": False}.get(str(body.get("side", "")))
    try:
        if what == "find":
            found, sure = B.find(str(body.get("opening", ""))[:80])
            ok = bool(found) and sure >= 0.8
            return {"ok": True, "name": found.name if ok else "", "moves": C._moves_text(_board_of(found.moves)) if ok else "", "white": bool(ok and found.by_white),
                    "near": [] if ok else B.near(str(body.get("opening", ""))[:80])}
        if what == "popular":
            return {"ok": True, "names": N.POPULAR, "count": len(B.book()[0])}
        if what == "pause":
            T.pause()
            return {"ok": True}
        if what == "continue":
            said = T.go_on()
        elif what == "play_on":
            board, g, said, mine = T.play_on()
            if mine:
                C.thinking.set()
                _reply_in_background(board, g)
        elif what == "start":
            found, sure = B.find(str(body.get("opening", ""))[:80])
            if not found or sure < 0.8:
                return {"error": "I do not know that opening. Try another name."}
            said = T.start(found, white, str(body.get("level", "")), str(body.get("mode", "")))[2]
        elif what in ("next", "again"):
            line = body.get("line")
            said = T.change(line if isinstance(line, int) else None, str(body.get("mode", "")), str(body.get("level", "")), white, 1 if what == "next" else 0)
        else:
            return {"error": "I do not know that button."}
    except C.ToolError as e:
        return {"error": str(e)}
    _say(said)
    return {"ok": True}


def _board_of(moves):
    b = chess.Board()
    for s in moves:
        b.push_san(s)
    return b


def do_explain():
    """The Explain button: the position in words, shown on the page and its first part said."""
    from tools import chess_lessons as T
    board, g = C._load()
    if board is None:
        return {"error": "There is no position to explain."}
    text = T.explain(board, "", chess.BLACK if g["jarvis"] == "white" else chess.WHITE)
    _say(" ".join(line.split(" Line:")[0] for line in text.split("\n")[:3]))
    return {"ok": True, "text": text}


def do_new(color, elo):
    try:
        elo = int(elo) if elo not in (None, "", "null", "full") else None
    except (TypeError, ValueError):
        elo = None
    if C.thinking.is_set():
        time.sleep(0.5)
    board, g, text = C.new_game(color or "white", elo, float(config.get("chess.think_seconds", 1.0)))
    _say(g["said"] if g.get("said") else f"New game, sir. You have {('white' if g['jarvis'] == 'black' else 'black')}. "
                                                 f"Level: {C.level_name(g.get('elo'))}. Your move.")
    return {"ok": True}


def do_undo():
    if C.thinking.is_set():
        return {"error": "Wait for my move first."}
    with C.game_lock:
        board, g = C._load()
        if board is None:
            return {"error": "No game."}
        return {"ok": True, "text": C.undo(board, g)}


def do_hint():
    with C.game_lock:
        board, g = C._load()
        if board is None or board.is_game_over():
            return {"error": "No move to suggest."}
        if g.get("lesson"):
            from tools import chess_lessons as T
            try:
                move, said = T.hint(board, g)
            except C.ToolError as e:
                return {"error": str(e)}
            return {"ok": True, "said": said}
    cp, best = C.evaluate(board, 1.0)
    if not best:
        return {"error": "No move to suggest."}
    with C.game_lock:
        b2, g2 = C._load()
        if b2 is not None and b2.fen() == board.fen():
            g2["hint"] = best.uci(); C._save(b2, g2)
    return {"ok": True, "san": board.san(best), "words": C.spoken(board, best)}


def do_resign():
    with C.game_lock:
        board, g = C._load()
        if board is None or board.is_game_over() or g.get("result") or g.get("lesson"):
            return {"error": "No game to resign."}
        g["result"] = f"You resigned: {g['jarvis']} wins."
        g["said"] = "Good game, sir. Want a rematch?"
        C._save(board, g)
    _say(g["said"])
    return {"ok": True}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):          # no other names (DNS rebinding)
            return False
        q = parse_qs(urlparse(self.path).query)
        return secrets.compare_digest((q.get("t") or [""])[0] or self.headers.get("X-Token", ""), TOKEN)

    def do_GET(self):
        if urlparse(self.path).path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if not self._ok():
            return self._send(403, {"error": "forbidden"})
        path = urlparse(self.path).path
        if path == "/":
            with open(PAGE, encoding="utf-8") as f:
                html = f.read().replace("__PIECES__", json.dumps(_pieces()))
            return self._send(200, html, "text/html")
        if path == "/state":
            _last_poll[0] = time.time()
            return self._send(200, state())
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._ok():
            return self._send(403, {"error": "forbidden"})
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 10_000)
            body = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, OSError):
            return self._send(400, {"error": "bad request"})
        path = urlparse(self.path).path
        try:
            if path == "/move":
                r = do_move(str(body.get("uci", ""))[:6], body.get("ply"))
            elif path == "/new":
                r = do_new(str(body.get("color", "white")), body.get("elo"))
            elif path == "/undo":
                r = do_undo()
            elif path == "/hint":
                r = do_hint()
            elif path == "/lesson":
                r = do_lesson(body if isinstance(body, dict) else {})
            elif path == "/explain":
                r = do_explain()
            elif path == "/resign":
                r = do_resign()
            else:
                return self._send(404, {"error": "not found"})
        except Exception as e:
            r = {"error": f"Something went wrong: {str(e)[:100]}"}
        self._send(200, r)


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False                          # on Windows "reuse" lets two programs share one port: the wrong Jarvis answers


def start():
    """Start the board server once; returns its address."""
    global _server, _port
    with _start_lock:
        if _server is None:
            port = int(config.get("chess.board_port", 8766) or 8766)
            try:
                _server = _Server(("127.0.0.1", port), _Handler)
            except OSError:
                _server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)      # that port is taken: any free one
            _server.daemon_threads = True
            _port = _server.server_address[1]
            threading.Thread(target=_server.serve_forever, daemon=True, name="chess-board").start()
    return f"http://127.0.0.1:{_port}/?t={TOKEN}"


def window_open():
    return time.time() - _last_poll[0] < 3.0


def _edge():
    for p in (shutil.which("msedge"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              shutil.which("chrome"), r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if p and os.path.isfile(p):
            return p
    return None


def open_window():
    """Open the board as its own app window (Edge/Chrome app mode), or in the normal browser."""
    url = start()
    if window_open():
        return url
    exe = _edge()
    if exe:
        subprocess.Popen([exe, f"--app={url}", "--window-size=1180,860", "--new-window"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)
    return url
