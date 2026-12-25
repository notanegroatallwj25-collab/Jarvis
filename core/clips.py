"""Ready-made voice clips: short phrases in his own voice, kept on this PC (workspace\\voice_clips), so they play at once
without asking the online voice service (which needs 1-5 seconds even for two words).

Chess moves are put together from small clips ("Knight" + "takes" + "f3" + "check"): about 90 clips cover every move.
They are made once, in the background, and again only when the voice or the speed is changed in the settings."""
import hashlib, os, re, threading, time
from core import config
from core.logger import log_action

FOLDER = os.path.join(config.ROOT, "workspace", "voice_clips")
FILLERS = ["On it, sir.", "Let me think about that.", "Yes sir?", "Jarvis is online.", "Your move.", "Dropped it, sir.",
           "One moment, sir: the free brains are busy.", "No answer, so I did not do it.",
           "Standing by. Say my name when you need me.", "Goodbye sir."]
FILLERS_AR = ["حاضر.", "دعني أفكر.", "لحظة واحدة، العقول المجانية مشغولة.", "تمام، تركتها."]
PIECES = ["Pawn", "Knight", "Bishop", "Rook", "Queen", "King"]
CHESS = (PIECES + [f"{f}{r}" for f in "abcdefgh" for r in range(1, 9)]
         + ["takes", "Check", "Checkmate", "Castles kingside", "Castles queenside", "promotes to a queen", "Blunder",
            "Mistake", "Inaccuracy", "Better was", "I win this one, sir. Good game.", "Well played, sir, you beat me.",
            "Good game, sir. Want a rematch?", "Taken back."])
_SAN = {"N": "Knight", "B": "Bishop", "R": "Rook", "Q": "Queen", "K": "King"}
_memory, _lock = {}, threading.Lock()
_warming = threading.Event()


def _key(text, lang):
    v = str(config.get("audio.tts_voice_ar" if lang == "ar" else "audio.tts_voice_en", ""))
    return hashlib.sha1(f"{v}|{config.get('audio.tts_rate', '+5%')}|{text}".encode()).hexdigest()[:20]


def get(text, lang="en"):
    """The clip's sound (int16 samples at 24000 Hz), or None when it is not on this PC yet."""
    k = _key(text, lang)
    if k in _memory:
        return _memory[k]
    path = os.path.join(FOLDER, k + ".npy")
    if not os.path.isfile(path):
        return None
    try:
        import numpy as np
        s = np.load(path, allow_pickle=False)
        if s.dtype != np.int16 or s.ndim != 1 or not len(s):
            raise ValueError("not a sound clip")
        _memory[k] = s
        return s
    except Exception:
        try:
            os.remove(path)                              # damaged: it is made again
        except OSError:
            pass
        return None


def trim(samples, keep=0.03, level=350, rate=24000):
    """Without the silence the voice service puts before and after every phrase."""
    import numpy as np
    loud = np.flatnonzero(np.abs(samples.astype(np.int32)) > level)
    if not len(loud):
        return samples
    pad = int(keep * rate)
    return samples[max(0, loud[0] - pad): loud[-1] + 2 * pad]


def put(text, lang, samples):
    import numpy as np
    s = np.array(trim(samples), dtype=np.int16)
    os.makedirs(FOLDER, exist_ok=True)
    path = os.path.join(FOLDER, _key(text, lang) + ".npy")
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as f:
        np.save(f, s)
    os.replace(tmp, path)
    _memory[_key(text, lang)] = s
    return s


def together(parts, lang="en", gap=0.05, rate=24000):
    """One sound from several clips, or None when one of them is missing."""
    import numpy as np
    out = []
    for p in parts:
        s = get(p, lang)
        if s is None:
            return None
        out += [s, np.zeros(int(gap * rate), dtype=np.int16)]
    return np.concatenate(out) if out else None


def _san(move):
    """'Nxd2+' -> ['Knight', 'takes', 'd2', 'Check']"""
    if move.startswith("O-O"):
        return ["Castles queenside" if move.startswith("O-O-O") else "Castles kingside"] + _end(move)
    m = re.match(r"^([NBRQK])?[a-h]?[1-8]?(x)?([a-h][1-8])(=[NBRQ])?", move)
    if not m:
        return None
    return ([_SAN.get(m.group(1), "Pawn")] + (["takes"] if m.group(2) else []) + [m.group(3)]
            + (["promotes to a queen"] if m.group(4) == "=Q" else []) + _end(move))


def _end(move):
    return ["Checkmate"] if "#" in move else ["Check"] if "+" in move else []


def chess_parts(text):
    """What he says in a chess game -> the clips that say it shorter, or None when it is not all known.
    'That was a blunder. Better was Nd2. I play queen takes pawn on b2, check.' ->
    Blunder / Better was / Knight / d2 / Queen / takes / b2 / Check"""
    out = []
    for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", (text or "").strip()):
        m = re.fullmatch(r"I play (castles (?:king|queen)side|(\w+) (takes|to)(?: \w+ on)? ([a-h][1-8]))(, promotes to a queen)?"
                         r"(, check(?:mate)?)?\.", s)
        if m:
            out += ([m.group(2).capitalize()] + (["takes"] if m.group(3) == "takes" else []) + [m.group(4)] if m.group(2)
                    else [m.group(1).capitalize()])
            out += (["promotes to a queen"] if m.group(5) else []) + ([m.group(6)[2:].capitalize()] if m.group(6) else [])
            continue
        m = re.fullmatch(r"That was an? (blunder|mistake|inaccuracy)\.", s)
        if m:
            out.append(m.group(1).capitalize()); continue
        m = re.fullmatch(r"Better was (\S+?)\.", s)
        if m:
            better = _san(m.group(1))
            if not better:
                return None
            out += ["Better was"] + better; continue
        if s in ("Checkmate.", "Checkmate!"):
            if out[-1:] != ["Checkmate"]:
                out.append("Checkmate")
            continue
        if s in ("I win this one, sir.", "Good game.", "Good game, sir.", "Want a rematch?"):
            whole = "I win this one, sir. Good game." if s.startswith("I win") else \
                "Good game, sir. Want a rematch?" if s == "Good game, sir." else ""
            out += [whole] if whole else []
            continue
        if s in CHESS or s in FILLERS:
            out.append(s); continue
        return None
    return out or None


def warm(texts, lang="en", make=None, pause=0.15):
    """Make the missing clips in the background, two at a time. Stops after a few failures (no internet)."""
    if make is None:
        from core import voice
        if voice._tts_engine != "edge":
            return None
        make = lambda t: voice._edge_audio(t if t[-1] in ".!?" else t + ".", lang)[0]

    def go():
        todo = [t for t in dict.fromkeys(texts) if get(t, lang) is None]
        if not todo:
            return
        t0, fails, made = time.time(), [0], [0]
        it = iter(todo)

        def worker():
            while fails[0] < 4:
                with _lock:
                    t = next(it, None)
                if t is None:
                    return
                try:
                    put(t, lang, make(t)); made[0] += 1
                except Exception:
                    fails[0] += 1
                    time.sleep(1)
                time.sleep(pause)
        ws = [threading.Thread(target=worker, daemon=True) for _ in range(2)]
        [w.start() for w in ws]; [w.join() for w in ws]
        log_action("VOICE_CLIPS", f"{made[0]} of {len(todo)} made in {time.time() - t0:.0f}s ({lang})")
    th = threading.Thread(target=go, daemon=True, name="voice clips")
    th.start()
    return th


def warm_all():
    """At start: his usual short phrases first, then the chess clips."""
    if _warming.is_set() or "audio.tts_rate" in config.OVERLAY:      # (not for the slower voice of Night mood)
        return
    _warming.set()

    def go():
        try:
            time.sleep(4)                                # the greeting goes first
            for texts, lang in ((FILLERS, "en"), (FILLERS_AR, "ar"), (CHESS, "en")):
                th = warm(texts, lang)
                if th:
                    th.join()
        finally:
            _warming.clear()
    threading.Thread(target=go, daemon=True, name="voice clips start").start()
