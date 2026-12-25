"""Chess coach for games on chess.com: in Jarvis's automation browser he reads the REAL board from the page (every piece is marked
'piece wp square-52'), in the user's own browser the address and the move list (tools\\_browser_chess.py). No guessing from a screenshot.

Fair play (hard rule in code): only games against the computer, analysis, lessons and puzzles. Help during a game
against a real person is cheating, breaks chess.com's rules and gets the account closed, so Jarvis refuses it."""
import re, threading, time
import chess
from core import config
from core.tool_registry import tool, ToolError

ALLOWED = re.compile(r"chess\.com/(play/computer|game/computer|analysis|lessons?|puzzles?|practice|drills|"
                     r"learn|explorer|play/coach|computer)", re.I)
HUMAN = re.compile(r"chess\.com/(game/live|game/daily|play/online|live|game/\d|play/arena|tournament)", re.I)

READ_JS = r"""
() => {
  const board = document.querySelector('wc-chess-board, chess-board');
  if (!board) return null;
  const pieces = [...board.querySelectorAll('.piece')].map(p => p.className);
  const hl = [...board.querySelectorAll('.highlight')].map(h => h.className);
  const over = !!document.querySelector('.game-over-modal-content, .game-over-header-component, [class*="game-over"]');
  let nodes = [...document.querySelectorAll('.main-line-ply')];
  if (!nodes.length) nodes = [...document.querySelectorAll('.move-list .node')];
  const moves = nodes.map(e => {
    const fig = e.querySelector('[data-figurine]');            // 'figurine' notation: the piece is an icon
    return ((fig ? fig.getAttribute('data-figurine') : '') + e.textContent).trim();
  }).filter(Boolean);
  return {pieces, hl, flipped: board.classList.contains('flipped'), over, moves};
}
"""


def _sq(code):
    """'52' -> e2"""
    return chess.square(int(code[0]) - 1, int(code[1]) - 1)


def board_from_page(data):
    """The page data -> (python-chess Board, the user's colour, last-move squares). Side to move comes from the
    move list when it can be read, otherwise from the highlighted last move."""
    if not data or not data.get("pieces"):
        raise ToolError("I cannot see a chess board on this page. Open the game in my browser (chess.com).")
    board = chess.Board(None)
    for cls in data["pieces"]:
        m = re.search(r"\b([wb])([pnbrqk])\b", cls)
        s = re.search(r"square-(\d\d)", cls)
        if m and s and s.group(1)[0] in "12345678" and s.group(1)[1] in "12345678":
            sym = m.group(2).upper() if m.group(1) == "w" else m.group(2)
            board.set_piece_at(_sq(s.group(1)), chess.Piece.from_symbol(sym))
    last = []
    for cls in data.get("hl") or []:
        s = re.search(r"square-(\d\d)", cls)
        if s:
            last.append(_sq(s.group(1)))
    moved_color = None
    for sq in last:
        p = board.piece_at(sq)
        if p:
            moved_color = p.color
    plies = len([m for m in (data.get("moves") or []) if re.search(r"[a-hKQRBNO]", m)])
    if plies:
        board.turn = chess.WHITE if plies % 2 == 0 else chess.BLACK
    elif moved_color is not None:
        board.turn = not moved_color
    else:
        board.turn = chess.WHITE
    rights = ""                                     # castling allowed while king and rook still stand at home
    for color, k, rk, rq, sk, sq_ in ((chess.WHITE, chess.E1, chess.H1, chess.A1, "K", "Q"),
                                      (chess.BLACK, chess.E8, chess.H8, chess.A8, "k", "q")):
        if board.piece_at(k) == chess.Piece(chess.KING, color):
            if board.piece_at(rk) == chess.Piece(chess.ROOK, color):
                rights += sk
            if board.piece_at(rq) == chess.Piece(chess.ROOK, color):
                rights += sq_
    board.set_castling_fen(rights or "-")
    user = chess.BLACK if data.get("flipped") else chess.WHITE
    replay = _replay(data.get("moves") or [])
    if replay is not None and replay.board_fen() == board.board_fen():
        return replay, user, last                    # the move list matches the board: exact castling, en passant
    if not board.is_valid():
        board.set_castling_fen("-")
    if board.king(chess.WHITE) is None or board.king(chess.BLACK) is None:
        raise ToolError("The board on the page is still loading or animating: ask me again in a second.")
    return board, user, last


def _replay(moves):
    """The game from its move list (SAN), or None if it cannot be read."""
    b = chess.Board()
    try:
        for m in moves:
            b.push_san(re.sub(r"[^A-Za-z0-9=+#\-]", "", m))
        return b
    except ValueError:
        return None


NOT_SEEN = ("I don't see a chess.com game, sir. Open the game against the bot in Brave, Chrome or Edge with its tab in front, and ask me again. "
            "I read the move list there; I can't work out a position from a picture.")


def _guard(url):
    if re.search(r"(?i)chess\.com", url or "") and HUMAN.search(url):
        raise ToolError("The chess.com page in front is an online game, not a game against the computer. I don't help during games against real people: "
                        "that is cheating on chess.com and gets the account closed. When it is over, open its game review or analysis and ask me again.")
    if not ALLOWED.search(url or ""):
        raise ToolError(NOT_SEEN)


def now():
    """(board, his colour or None = not known, squares of the last move) of the chess.com game: Jarvis's own browser window, or else the topmost one of his."""
    from tools import browser, _browser_chess as E
    if browser.is_open():
        try:
            url, data = _read()
        except Exception:
            url, data = "", None
        if re.search(r"(?i)chess\.com", url) and data and data.get("pieces"):
            _guard(url)
            return board_from_page(data)
    try:
        found = E.windows()
    except Exception as e:
        raise ToolError(f"I can't read your browser window right now, sir ({type(e).__name__}).")
    if not found:
        raise ToolError(NOT_SEEN)
    hwnd, address = found[0]
    _guard(address)
    try:
        board = E.game(hwnd)
    except E.Unclear as e:
        raise ToolError(str(e))
    except Exception as e:
        raise ToolError(f"I can't read the chess page right now, sir ({type(e).__name__}). Ask me again in a moment.")
    last = [board.peek().from_square, board.peek().to_square] if board.move_stack else []
    return board, None, last


def _read():
    from tools.browser import B, _page

    def go(b):
        page = _page(b)
        return page.url, page.evaluate(READ_JS)
    return B().run(go, timeout=20)


def _last_move_words(board, last):
    """Name the last move from the highlighted squares, e.g. 'knight to f6'."""
    if len(last) < 2:
        return ""
    to = next((s for s in last if board.piece_at(s)), None)
    if to is None:
        return ""
    p = board.piece_at(to)
    from tools.chess_tools import NAME
    return f"{NAME[p.piece_type]} to {chess.square_name(to)}"


def advice(board, user, seconds=1.2):
    from tools import chess_tools as C
    with C._lock:
        C.engine().configure({"UCI_LimitStrength": False})
        info = C.engine().analyse(board, chess.engine.Limit(time=seconds))
    pv = info.get("pv") or []
    if not pv:
        return None, C._score_words(info["score"]) if "score" in info else ""
    return pv[0], C._score_words(info["score"])


@tool("chess_read_site_board",
      "Read the chess board of the game the user plays on chess.com (against a BOT) in his own browser or in Jarvis's, "
      "and give the best move for him. Use this for 'look at my screen, what should I play', 'what did he play' in a chess.com game. "
      "Never use chess_move for a chess.com game (chess_move is only Jarvis's own live board).",
      {"seconds": {"type": "number", "description": "thinking time, default 1.5"}}, required=[])
def chess_read_site_board(seconds=1.5):
    import chess.engine  # noqa: F401  (Limit)
    from tools import chess_tools as C
    board, user, last = now()
    C.know(board)
    side = "White" if board.turn == chess.WHITE else "Black"
    you = "" if user is None else f"you are {'white' if user == chess.WHITE else 'black'}. "
    head = f"chess.com game: {you}{side} to move. Position (FEN): {board.fen()}."
    moved = _last_move_words(board, last)
    if moved:
        head += f" Last move: {moved}."
    if board.is_game_over():
        return head + C._over(board)
    best, score = advice(board, user, float(seconds or 1.5))
    if user is not None and board.turn != user:
        return head + f" It is the bot's turn, not yours: wait for its move. Evaluation: {score}."
    if not best:
        return head + " There is no legal move."
    return (head + f" Best move for {'you' if user is not None else side}: {board.san(best)} ({C.spoken(board, best)}). Evaluation: {score}.")


# ---------------------------------------------------------------- watch mode: he keeps looking and tells you
_watch = {"on": False, "thread": None, "last_fen": "", "said": 0}
SETTLED = 3.5            # seconds without a move: a bot has answered by then, so it is his turn


def _watch_loop():
    from tools import chess_tools as C
    from core import voice
    misses, me, seen, since, told, warned, side = 0, _watch.get("me"), "", 0.0, "", False, ""
    mine = _watch.get("run")
    while _watch["on"] and _watch.get("run") == mine:
        time.sleep(float(config.get("chess.watch_seconds", 1.0)))
        try:
            board, user, last = now()
            misses = 0
        except ToolError as e:
            if "no moves in its move list yet" in str(e):
                continue                                   # the game has not begun
            misses += 1
            if "not a game against the computer" in str(e):
                _watch["on"] = False
                voice.say("I stopped watching, sir: this is an online game, not a game against the computer.", wait=False)
                break
            if misses == 8 and not warned:
                warned = True
                voice.say("I can't see the chess game any more, sir. Keep its tab in front.", wait=False)
            if misses > 90:
                _watch["on"] = False
                voice.say("I stopped watching the chess game, sir. I can't see it.", wait=False)
                break
            continue
        except Exception:
            misses += 1
            if misses > 90:
                _watch["on"] = False
                break
            continue
        if not _watch["on"] or _watch.get("run") != mine:
            break
        me = user if user is not None else _watch.get("me", me)
        key = board.board_fen() + ("w" if board.turn else "b")
        if key != seen:
            if len(board.move_stack) < _watch.get("plies", 0) - 2 and user is None:
                me = _watch["me"] = _watch["asked"]        # a new game: maybe the other colour
            seen, since = key, time.time()
            _watch["plies"] = len(board.move_stack)
        if board.is_game_over():
            voice.say("The game is over, sir." + C._over(board), wait=False)
            _watch["on"] = False
            break
        if key == told:
            continue
        if me is None:
            if time.time() - since < SETTLED:
                continue
            me = _watch["me"] = board.turn                 # the bot has had its time: the one to move is he
            side = f"You play {'White' if me else 'Black'}. "   # said once: he can correct it ("I'm black")
        if board.turn != me:
            continue                                       # the bot is thinking
        told = _watch["last_fen"] = key
        C.know(board)
        best, score = advice(board, me, 1.0)
        if not best or not _watch["on"] or _watch.get("run") != mine:
            continue
        moved = _last_move_words(board, last)
        voice.say(side + (f"He played {moved}. " if moved else "") + f"I suggest {C.spoken(board, best)}.", wait=False, group="chess")
        _watch["said"] += 1
        side = ""


@tool("chess_site_coach",
      "Start or stop watching the user's chess.com game against a BOT (in his own browser or in Jarvis's): after every "
      "bot move Jarvis says the move and suggests the best answer, until stopped or the game ends. For 'stay with me', 'keep looking at my game', 'tell me the best move every move'.",
      {"action": {"type": "string", "enum": ["start", "stop"]},
       "color": {"type": "string", "enum": ["white", "black"], "description": "the user's colour, only if he said it"}}, required=["action"])
def chess_site_coach(action="start", color=""):
    if action == "stop":
        was = _watch["on"]
        _watch["on"] = False
        return "Stopped watching the chess game." if was else "I was not watching a chess game."
    asked = {"white": chess.WHITE, "black": chess.BLACK}.get((color or "").lower())
    if _watch["on"]:
        if asked is not None:
            _watch.update(me=asked, asked=asked)
            return f"I am still watching the game. You are {color.lower()}."
        return "I am already watching the game."
    try:
        _, user, _ = now()
    except ToolError as e:
        if "no moves in its move list yet" not in str(e):
            return "TELL HIM THIS and name no move: " + str(e)
        user = None                                        # the game has not begun: he may start watching already
    _watch.update(on=True, last_fen="", said=0, me=user if user is not None else asked, asked=asked, plies=0, run=time.time())
    _watch["thread"] = threading.Thread(target=_watch_loop, daemon=True, name="chess-coach")
    _watch["thread"].start()
    me = _watch["me"]
    return ("Watching your chess.com game" + ("" if me is None else f" (you are {'white' if me == chess.WHITE else 'black'})") + ". After every move of "
            "the bot I tell you the best answer. Say 'stop watching the chess game' to end.")


# ---------------------------------------------------------------- start a bot game on chess.com
_POPUP_OK = re.compile(r"^(got it!?|start|ok|okay|continue|close|no thanks|maybe later|skip)$", re.I)


def _dismiss(page):
    """Close chess.com's welcome / tip pop-ups that cover the buttons ('Got it!', 'Start')."""
    for _ in range(3):
        closed = False
        for dlg in page.locator("dialog[open], [role=dialog]").all():
            try:
                if not dlg.is_visible():
                    continue
                for btn in dlg.locator("button").all():
                    label = (btn.inner_text() or btn.get_attribute("aria-label") or "").strip()
                    if btn.is_visible() and _POPUP_OK.match(label):
                        btn.click(timeout=3000); closed = True; page.wait_for_timeout(500)
                        break
            except Exception:
                continue
        if not closed:
            return


def _bot_names(page):
    return page.eval_on_selector_all("li.bot-component", "els => els.map(e => e.dataset.botSelectionName)")


def _find_bot(page, wanted):
    """Open the bot groups one by one until the bot is in the list. Returns (name or None, all names seen)."""
    import difflib
    seen = []

    def match():
        names = [n for n in _bot_names(page) if n]
        seen.extend(n for n in names if n not in seen)
        low = {n.lower(): n for n in names}
        if wanted.lower() in low:
            return low[wanted.lower()]
        close = difflib.get_close_matches(wanted.lower(), list(low), n=1, cutoff=0.75)
        return low[close[0]] if close else None
    found = match()
    areas = page.locator(".bot-group-accordion-toggleClickArea")
    for i in range(areas.count()):
        if found:
            break
        try:
            areas.nth(i).click(timeout=3000); page.wait_for_timeout(450)
        except Exception:
            continue
        found = match()
    return found, seen


@tool("chess_com_play_bot",
      "Start a game against a named bot on chess.com (Martin, Grook, Nelson, Level 5, Magnus Carlsen...) in Jarvis's "
      "automation browser: opens the bot page, closes pop-ups, finds the bot in its group, picks it and presses Play. "
      "Then chess_site_coach can watch the game. For a game against Jarvis himself use chess_new_game instead.",
      {"bot": {"type": "string", "description": "the bot's name as he said it; empty = the one already selected"}},
      required=[], risk=__import__("core.permissions", fromlist=["x"]).CONFIRM, group="browser",
      describe=lambda a: f"start a chess.com game against the bot {a.get('bot') or '(the selected one)'} in the browser")
def chess_com_play_bot(bot=""):
    from tools.browser import B, _page

    def go(b):
        page = _page(b)
        if "chess.com/play/computer" not in page.url:
            page.goto("https://www.chess.com/play/computer", wait_until="domcontentloaded", timeout=40000)
        page.wait_for_selector("wc-chess-board, li.bot-component", timeout=25000, state="attached")
        page.wait_for_timeout(1200)
        _dismiss(page)
        name, seen = (None, [])
        if bot.strip():
            name, seen = _find_bot(page, bot.strip())
            if not name:
                import difflib
                near = difflib.get_close_matches(bot.lower(), [s.lower() for s in seen], n=3, cutoff=0.4)
                near = [s for s in seen if s.lower() in near]
                return ("NOT FOUND", f"chess.com has no bot called '{bot}'."
                        + (f" Closest names: {', '.join(near)}." if near else f" There are {len(seen)} bots, e.g. "
                           + ", ".join(seen[:8]) + "."))
            page.locator(f'li.bot-component[data-bot-selection-name="{name}"]').first.click(timeout=5000)
            page.wait_for_timeout(700)
            _dismiss(page)
        play = page.locator("button.bot-selection-cta-button-button")
        if not play.count():
            play = page.get_by_role("button", name=re.compile(r"^\s*play\s*$", re.I))
        if not play.count():
            return ("NOT FOUND", "I picked the bot but cannot find the Play button: press Play on the page, sir.")
        play.last.click(timeout=8000)
        page.wait_for_timeout(1800)
        _dismiss(page)
        opponent = page.locator(".player-component .user-username-component, [data-test-element='user-tagline-username']")
        who = opponent.first.inner_text().strip() if opponent.count() else (name or "the bot")
        return ("OK", f"The game against {who} has started on chess.com (in my browser). You are white: your move. "
                      "Say 'watch my chess game' and I will suggest moves after each of the bot's moves.")
    status, text = B().run(go, timeout=90)
    if status != "OK":
        raise ToolError(text)
    return text
