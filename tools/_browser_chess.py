"""The chess.com game in the user's OWN browser window, read exactly: the address and the move list, the way a screen reader reads them
(Windows UI Automation). No picture is used, so any board or piece design works. Nothing is clicked, typed or changed.

The address decides (fair play, tools\\chess_site.py): only games against the computer, analysis and the like. A page whose address cannot be read is refused."""
import re
import chess

EXES = ("brave.exe", "chrome.exe", "msedge.exe")
_SAN = re.compile(r"^([KQRBN]?)([a-h]?[1-8]?)(x?)([a-h][1-8])(?:=?([QRBN]))?[+#]?$")
_CASTLE = re.compile(r"^[O0]-[O0](-[O0])?[+#]?$")
_ICON = re.compile("[\u2654-\u265f\ue000-\uf8ff]")
_UNICODE = {**dict(zip("♔♕♖♗♘♙", "KQRBNP")), **dict(zip("♚♛♜♝♞♟", "KQRBNP"))}


class Unclear(Exception):
    """The text for the user is the message."""


def on_screen():
    """Is a chess site open in one of his browser windows? (only the window titles)"""
    from core import desktop
    return any(w.exe in EXES and re.search(r"(?i)\bchess\b", w.title) for w in desktop.windows())


def windows():
    """[(hwnd, address)] of browser windows with chess.com in front, the topmost window first."""
    from core import desktop
    import win32gui
    out = []
    for w in desktop.windows():
        if w.exe in EXES and w.cls.startswith("Chrome_WidgetWin") and not win32gui.IsIconic(w.hwnd) and "chess" in w.title.lower():
            try:
                address = desktop.Browser(w).look()[1]
            except Exception:
                continue
            if re.match(r"(?i)^(?:https?://)?(?:www\.)?chess\.com(?:/|$)", address or ""):
                out.append((w.hwnd, address))
    return out


def texts(hwnd):
    """Every text on the page, in reading order."""
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        api = auto.uiautomation._AutomationClient.instance().IUIAutomation
        ask = api.CreateCacheRequest()
        ask.AddProperty(30005)                                   # the name
        found = api.ElementFromHandle(hwnd).FindAllBuildCache(4, api.CreatePropertyCondition(30003, 50020), ask)     # descendants, texts
        return [found.GetElement(i).CachedName or "" for i in range(found.Length)]


def tokens(words):
    """The page's texts -> the moves [(piece letter, icon or '' = a pawn or not known, the rest)]. The list begins at '1.'"""
    best, out, icon, on = [], [], "", False
    for raw in words:
        for w in re.sub(r"([\u2654-\u265f\ue000-\uf8ff])", r" \1 ", raw).split():
            if re.fullmatch(r"1\.(?!\.)", w):
                best, out, icon, on = max(best, out, key=len), [], "", True
                continue
            if not on or re.fullmatch(r"\d+\.+", w):
                continue
            if re.fullmatch(r"[kqrbnpKQRBNP]", w):                # chess.com's piece icons are letters in a special font: n = white knight, N = black
                icon = w.upper()
                continue
            if _ICON.fullmatch(w):
                icon = _UNICODE.get(w, w)
                continue
            if _CASTLE.match(w) or _SAN.match(w):
                out.append((icon, w.replace("0", "O") if _CASTLE.match(w) else w))
            icon = ""
    return max(best, out, key=len)


def _fits(board, icon, san, known):
    """The legal moves that this entry can be, each with what it says about the icon."""
    if _CASTLE.match(san):
        want = san.count("O") == 3
        return [(m, None) for m in board.legal_moves if board.is_castling(m) and board.is_queenside_castling(m) == want]
    letter, start, takes, to, promo = _SAN.match(san).groups()
    piece = letter or (icon if icon in "KQRBNP" else known.get(icon, "")) if (letter or icon) else "P"
    out = []
    for m in board.legal_moves:
        kind = board.piece_type_at(m.from_square)
        name = chess.piece_symbol(kind).upper()
        if m.to_square != chess.parse_square(to) or board.is_castling(m) or bool(takes) != board.is_capture(m):
            continue
        if (piece and name != piece) or (not piece and name == "P") or not all(c in chess.square_name(m.from_square) for c in start):
            continue
        if (m.promotion and promo and chess.piece_symbol(m.promotion).upper() != promo) or (bool(promo) and not m.promotion) or (m.promotion and not promo and m.promotion != chess.QUEEN):
            continue
        if ("+" in san or "#" in san) != board.gives_check(m):
            continue
        if not start and piece != "" and sum(1 for o in board.legal_moves if o.to_square == m.to_square and board.piece_type_at(o.from_square) == kind and o.promotion == m.promotion) > 1:
            continue                                              # the page would have written which one
        out.append((m, name if icon and icon not in "KQRBNP" and not letter else None))
    return out


def replay(entries, most=20000):
    """The game. Icons are learned from what is legal; two different possible games = Unclear, never a guess."""
    ends, steps = {}, [0]

    def go(board, i, known):
        steps[0] += 1
        if steps[0] > most or len(ends) > 1:
            return
        if i == len(entries):
            ends.setdefault(board.fen(), board.copy())
            return
        icon, san = entries[i]
        for m, name in _fits(board, icon, san, known):
            if name and icon not in known and name in [v for k, v in known.items() if _side(k, known) == i % 2]:
                continue
            board.push(m)
            go(board, i + 1, {**known, icon: name, "side " + icon: i % 2} if name and icon not in known else known)
            board.pop()
    go(chess.Board(), 0, {})
    if len(ends) != 1 or steps[0] > most:
        raise Unclear("I can't read the move list on the chess page clearly, sir." if not ends else
                      "The move list on the chess page can be read in two ways, sir. In the chess.com settings, switch the piece notation to text and ask me again.")
    return next(iter(ends.values()))


def _side(icon, known):
    return known.get("side " + icon, -1)


def game(hwnd):
    """The board of the page now. Only games from the normal start position have a move list that can be replayed."""
    words = texts(hwnd)
    found = tokens(words)
    if not found and any(w.strip().lower() == "starting position" for w in words):
        return chess.Board()
    if not found:
        raise Unclear("I see the chess.com page, sir, but no moves in its move list yet. Make a move, or open the list of moves, and ask me again.")
    return replay(found)
