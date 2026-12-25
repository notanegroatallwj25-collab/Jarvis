"""The book of openings: about 3,700 named openings and variations (core/openings.tsv, public domain, works offline).
Finds an opening by the name he says, names the opening on the board, and knows which moves are book moves."""
import difflib, functools, os, re, threading, unicodedata
import chess
from core.config import ROOT

FILE = os.path.join(ROOT, "core", "openings.tsv")
_SAME = [(r"\bspanish(?: opening| game)?\b", "ruy lopez"), (r"\bdefence\b", "defense"), (r"\bqga\b", "queens gambit accepted"), (r"\bqgd\b", "queens gambit declined"),
         (r"\bkid\b", "kings indian defense"), (r"\bpetroffs?\b|\brussian (?:defense|game)\b", "petrovs"), (r"\bcenter\b|\bcentre\b", "center"),
         (r"\bscholars? mate\b|\bfour move (?:check ?)?mate\b|\bwayward queen\b", "wayward queen attack"), (r"\bgiuoco pianissimo\b", "giuoco pianissimo"),
         (r"\bnimzo(?: indian)?\b(?! larsen)", "nimzo indian"), (r"\breti\b", "reti"), (r"\bcounter gambit\b", "countergambit"),
         (r"\bfried liver\b(?: attack)?", "fried liver attack"), (r"\bcar[oa]l? ?(?:k|c)ann?\b|\bkar[oa]l? ?(?:k|c)ann?\b|\bcara ?can\b", "caro kann"),
         (r"\bnaj ?dorf\b|\bnigh ?dorf\b|\bnye ?dorf\b", "najdorf"), (r"\bdenish\b|\bdanis\b|\bdanich\b", "danish"), (r"\bsicil(?:y|ia|ion)\b", "sicilian"),
         (r"\b(?:kings|queens|scotch|evans|vienna|danish|benko|budapest|englund|smith morra) (?:gambet|gambits|gamut|gambles?)\b", lambda m: m.group(0).rsplit(" ", 1)[0] + " gambit"),
         (r"\bfrom gambit\b|\bfroms gambit\b", "from gambit"), (r"\bdragon\b", "dragon"), (r"\bbongcloud\b|\bbong cloud\b", "bongcloud")]
_FILLER = {"the", "a", "an", "opening", "openings", "game", "chess", "variation", "line", "lines", "of", "in", "and", "with", "for", "please", "system", "attack", "defense", "main",
           "as", "white", "black", "it", "me", "to", "my", "full", "lesson"}
# what people mean by a short name (the book itself would pick a rare line, or has the name only with a variation)
_MEANT = {"fried liver attack": "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Nxd5 Nxf7", "kings indian": "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6", "kings indian defense": "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6", "london": "d4 d5 Nf3 Nf6 Bf4", "london system": "d4 d5 Nf3 Nf6 Bf4",
          "catalan": "d4 Nf6 c4 e6 g3", "reti": "Nf3 d5 c4", "stonewall": "d4 f5 g3 Nf6 Bg2 e6 Nf3 d5", "stonewall dutch": "d4 f5 g3 Nf6 Bg2 e6 Nf3 d5", "pirc": "e4 d6 d4 Nf6 Nc3 g6", "pirc defense": "e4 d6 d4 Nf6 Nc3 g6",
          "italian": "e4 e5 Nf3 Nc6 Bc4", "dragon": "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6", "sicilian dragon": "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6", "grunfeld": "d4 Nf6 c4 g6 Nc3 d5", "colle": "d4 d5 Nf3 Nf6 e3",
          "smith morra": "e4 c5 d4 cxd4 c3", "morra": "e4 c5 d4 cxd4 c3", "smith morra gambit": "e4 c5 d4 cxd4 c3", "alapin": "e4 c5 c3", "benoni": "d4 Nf6 c4 c5 d5 e6", "modern benoni": "d4 Nf6 c4 c5 d5 e6", "slav": "d4 d5 c4 c6",
          "najdorf": "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6", "marshall": "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 O-O c3 d5", "scandinavian": "e4 d5", "french": "e4 e6", "scotch": "e4 e5 Nf3 Nc6 d4", "vienna": "e4 e5 Nc3",
          "vienna gambit": "e4 e5 Nc3 Nf6 f4", "englund": "d4 e5", "dutch": "d4 f5", "english": "c4", "philidor": "e4 e5 Nf3 d6", "alekhine": "e4 Nf6", "alekhines": "e4 Nf6", "budapest": "d4 Nf6 c4 e5", "stafford": "e4 e5 Nf3 Nf6 Nxe5 Nc6",
          "budapest gambit": "d4 Nf6 c4 e5", "benko": "d4 Nf6 c4 c5 d5 b5", "benko gambit": "d4 Nf6 c4 c5 d5 b5", "jobava london": "d4 Nf6 Nc3 d5 Bf4", "jobava": "d4 Nf6 Nc3 d5 Bf4", "kings indian attack": "e4 e6 d3 d5 Nd2 Nf6 Ngf3",
          "berlin": "e4 e5 Nf3 Nc6 Bb5 Nf6", "berlin defense": "e4 e5 Nf3 Nc6 Bb5 Nf6", "traxler": "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 Bc5", "queens indian": "d4 Nf6 c4 e6 Nf3 b6", "four knights": "e4 e5 Nf3 Nc6 Nc3 Nf6", "two knights": "e4 e5 Nf3 Nc6 Bc4 Nf6"}
_lock = threading.Lock()


class Opening:
    def __init__(self, eco, name, moves):
        self.eco, self.name, self.moves = eco, name, moves          # moves: a tuple of SAN
        self.family = name.split(":")[0]

    @property
    def by_white(self):
        """Whose opening it is: whoever made its last move chose it."""
        return len(self.moves) % 2 == 1

    def __repr__(self):
        return f"<{self.name}: {' '.join(self.moves)}>"


def plain(name):
    t = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"['`]", "", t)
    t = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()
    for rx, to in _SAME:
        t = re.sub(rx, to, t)
    return t


@functools.lru_cache(maxsize=1)
def book():
    """(all openings, {moves: opening}, {moves: {next move: how many book lines go through it}})"""
    rows, by_moves, tree = [], {}, {}
    with open(FILE, encoding="utf-8") as f:
        for line in f:
            if line.startswith("#") or line.count("\t") != 2:
                continue
            eco, name, moves = line.rstrip("\n").split("\t")
            o = Opening(eco, name, tuple(moves.split()))
            rows.append(o)
            by_moves.setdefault(o.moves, o)
            for i in range(len(o.moves)):
                kids = tree.setdefault(o.moves[:i], {})
                kids[o.moves[i]] = kids.get(o.moves[i], 0) + 1
    return rows, by_moves, tree


@functools.lru_cache(maxsize=1)
def _names():
    return [(plain(o.name), o) for o in book()[0]]


def children(moves):
    """{book move: weight} after these moves."""
    return dict(book()[2].get(tuple(moves), {}))


def name_of(moves):
    """The opening of these moves: the longest one the book knows (None before move one)."""
    by = book()[1]
    moves = tuple(moves)
    for n in range(len(moves), 0, -1):
        if moves[:n] in by:
            return by[moves[:n]]
    return None


def _at(moves):
    """An opening for these moves, also when the book has no name for exactly them."""
    moves = tuple(moves.split())
    o = name_of(moves)
    return Opening(o.eco, o.name, moves) if o else None


def _hit(word, words):
    """1 = the word is there, 0.8 = almost (a hearing mistake), 0 = no."""
    if word in words:
        return 1.0
    return 0.8 if len(word) >= 5 and difflib.get_close_matches(word, words, 1, 0.8) else 0.0


def find(said):
    """(opening, how sure 0..1) for the name he said; (None, 0) when nothing fits."""
    q = plain(said)
    short = " ".join(w for w in q.split() if w not in ("the", "opening", "chess", "a", "of", "variation", "line", "lines", "main", "lesson", "please"))
    for key in (q, short, re.sub(r" (?:defense|game|attack|system|variation)$", "", short)):
        if key in _MEANT:
            return _at(_MEANT[key]), 1.0
    words = [w for w in q.split() if w not in _FILLER]
    if not words:
        words = [w for w in q.split() if w in ("center", "game")]
        if not words:
            return None, 0.0
    best, score = None, 0.0
    extra = [w for w in q.split() if w in _FILLER]
    for name, o in _names():
        have = name.split()
        hits = [_hit(w, have) for w in words]
        if min(hits) == 0:
            continue
        s = sum(hits) / len(words)
        rest = len([w for w in have if w not in words and w not in _FILLER])
        s -= 0.02 * rest + 0.002 * len(o.moves) - 0.01 * sum(w in have for w in extra)
        if s > score:
            best, score = o, s
    if best:
        sure = sum(_hit(w, plain(best.name).split()) for w in words) / len(words)
        return best, sure
    return None, 0.0


def near(said, n=4):
    """Names that sound like it, for 'I do not know that one, did you mean ...'."""
    q = plain(said)
    heads = {}
    for name, o in _names():
        heads.setdefault(plain(o.family), o.family)
    words = {w for w in q.split() if w not in _FILLER}
    some = [o.name for name, o in _names() if words & set(name.split())][:n]
    return (some + [heads[h] for h in difflib.get_close_matches(q, list(heads), n, 0.45) if heads[h] not in some])[:n]


@functools.lru_cache(maxsize=1)
def _one_word_names():
    """Words that can only mean a chess opening ('najdorf', 'sicilian'), not everyday words."""
    every = "sicilian najdorf caro-kann grunfeld nimzo ruylopez catalan benoni benko pirc alekhine petrov philidor scandinavian fried-liver stafford englund smith-morra evans"
    return set(re.split(r"[ -]", every)) - {"fried", "smith", "evans", "liver"}


def mentions(text):
    """True when he talks about chess openings, by the word or by a name."""
    t = re.sub(r" (?:for|as|at) (?:an? )?(?:beginners?|intermediate|advanced|experts?|white|black)\b.*", "", plain(text))
    if re.search(r"\bgambits?\b|\bcountergambit\b|\bchess\b", t):
        return True
    words = set(t.split())
    if words & _one_word_names() or re.search(r"caro kann|ruy lopez|fried liver|kings indian|queens indian|nimzo indian|smith morra|london system|bongcloud|italian game|scotch game|vienna game", t):
        return True
    return bool(re.search(r"\b(opening|defense|attack|variation|system)\b", t)) and find(re.sub(r".*\b(?:teach|show|learn|explain|train|practi[cs]e|play|against)\b(?: me)?", "", t))[1] >= 1.0
