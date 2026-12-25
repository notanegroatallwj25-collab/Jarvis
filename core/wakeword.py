"""Offline "Hey Jarvis" wake word (openWakeWord, free, Apache-2.0; its ready-made hey_jarvis model).

It listens to the microphone sound in 80 ms frames on the processor (a few percent of one core), so in
audio.listen_mode: wake_word the big speech recognizer only runs after "Hey Jarvis" (or during a conversation,
a question, or while he is talking: so "stop" always works). Nothing leaves the PC.

score(samples) feeds int16 16 kHz audio and returns the highest score in it (0-1).
hits: times when the wake word was heard (time.time() of the end of the frame).
near: sounds a little like it (an accent, a quiet microphone): the recognizer then checks if his name is really in the words.

A voice trained in Settings (core/voiceprint.py) HELPS: that person is heard more easily, everybody else as before. Only with
audio.personal_wake_word (my voice only) are other voices refused."""
import collections, os, pickle, threading, time
from core import config
from core.logger import log_action

_model = None
_lock = threading.Lock()
hits = collections.deque(maxlen=20)
near = collections.deque(maxlen=20)
NEAR = 0.08
_version = 0                          # goes up when the trained voice changes: the listening thread then loads again
processed_until = 0.0                 # time.time() of the newest sound already checked
last_score = 0.0
error = ""
personal = False                      # True when the model checks that it is HIS voice
FRAME = 1280                          # 80 ms at 16 kHz, what the model expects


def model_path():
    import openwakeword
    d = os.path.join(os.path.dirname(openwakeword.__file__), "resources", "models")
    return os.path.join(d, "hey_jarvis_v0.1.onnx")


class Detector:
    """The ready-made model, plus the trained voice when there is one."""

    def __init__(self):
        from openwakeword.model import Model
        if not os.path.exists(model_path()):
            from openwakeword import utils
            utils.download_models(["hey_jarvis"])
        self.model = Model(wakeword_models=[model_path()], inference_framework="onnx")
        self.name = next(iter(self.model.models))
        self.voice, self.gate, self.only_mine = None, 0.1, False
        try:
            from core import voiceprint
            if voiceprint.trusted():                     # made on this PC, checked file
                with open(voiceprint.MODEL, "rb") as f:
                    self.voice = pickle.load(f)
                self.gate, self.only_mine = voiceprint.gate(), voiceprint.active()
        except Exception as e:
            log_action("WAKEWORD_ERROR", f"trained voice not used: {e}")

    def reset(self):
        self.model.reset()

    def predict(self, frame):
        s = float(max(self.model.predict(frame).values(), default=0.0))
        if self.voice is None or s < self.gate:
            return 0.0 if self.only_mine else s
        his = float(self.voice.predict_proba(self.model.preprocessor.get_features(self.model.model_inputs[self.name]))[0][-1])
        return his if self.only_mine else max(s, his)


def load():
    """Load once. Downloads the small models (about 5 MB) the first time only."""
    global _model, error, personal
    with _lock:
        if _model is None:
            try:
                _model = Detector()
                personal, error = _model.only_mine, ""
            except Exception as e:
                error = f"{type(e).__name__}: {e}"
                log_action("WAKEWORD_ERROR", error)
                raise
        return _model


def unload():
    """Everything loads again (after the voice was trained, switched or deleted)."""
    global _model, personal, _version
    with _lock:
        _model, personal = None, False
        _version += 1


def reset():
    if _model is not None:
        _model.reset()


def score(samples):
    """Highest wake word score (0-1) in this audio (int16 numpy array, 16 kHz)."""
    global last_score
    m = load()
    best = 0.0
    for i in range(0, len(samples) - FRAME + 1, FRAME):
        best = max(best, m.predict(samples[i:i + FRAME]))
    last_score = best
    return best


def threshold():
    return float(config.get("audio.wake_threshold", 0.5))


class Listener:
    """Runs in its own thread: gets microphone blocks, checks them, remembers when the wake word was heard."""

    def __init__(self, on_hit=None):
        import numpy as np
        self.np = np
        self.q = collections.deque(maxlen=400)       # 20 s of 50 ms blocks at most (never grows without limit)
        self.cv = threading.Condition()
        self.buf = np.zeros(0, dtype=np.int16)
        self.on_hit = on_hit
        self.cooldown_until = 0.0
        self.quiet_blocks = 0
        self.resting = False
        self.preroll = collections.deque(maxlen=10)    # 0.5 s of 50 ms blocks
        self.rested_blocks = 0
        self.det, self.version = None, -1              # its own detector: training uses the other one at the same time
        threading.Thread(target=self._loop, daemon=True, name="wake word").start()

    def feed(self, data, t, rate=16000, loud=True):
        """loud: the microphone heard more than room noise in this block. After 2 s of only room noise the model
        rests (no work at all in a quiet room); the last 0.5 s are kept and checked first when sound starts again."""
        with self.cv:
            self.q.append((data, t, rate, loud))
            self.cv.notify()

    def _loop(self):
        global error
        while True:
            try:
                self._step()
            except Exception as e:                           # it must never die silently: then he would hear nobody
                error = f"{type(e).__name__}: {e}"
                log_action("WAKEWORD_ERROR", error)
                self.det = None
                time.sleep(0.5)

    def _step(self):
        global processed_until
        if self.det is None or self.version != _version:
            self.version = _version
            self.det = Detector()
        with self.cv:
            while not self.q:
                self.cv.wait(1.0)
            data, t, rate, loud = self.q.popleft()
        if not loud:
            self.quiet_blocks += 1
            if self.quiet_blocks * len(data) / 2 / rate > 2.0:      # 2 s of sound with only room noise
                if not self.resting:
                    self.resting = True
                self.preroll.append((data, rate))
                self.rested_blocks += 1
                processed_until = t
                return
        else:
            self.quiet_blocks = 0
            if self.resting:                               # sound again: first the half second before it
                self.resting = False
                for d, r in list(self.preroll):
                    self._add(d, r)
                self.preroll.clear()
        self._add(data, rate)
        self._check(t)
        processed_until = t

    def _add(self, data, rate):
        a = self.np.frombuffer(data, dtype=self.np.int16)
        if rate != 16000:                                    # the model needs 16 kHz
            n = int(len(a) * 16000 / rate)
            a = self.np.interp(self.np.linspace(0, len(a) - 1, n), self.np.arange(len(a)), a).astype(self.np.int16)
        self.buf = self.np.concatenate([self.buf, a])

    def _check(self, t):
        while len(self.buf) >= FRAME:
            frame, self.buf = self.buf[:FRAME], self.buf[FRAME:]
            s = self.det.predict(frame)
            if s >= threshold() and t < self.cooldown_until and hits:
                hits[-1] = (hits[-1][0], max(hits[-1][1], s))  # same "Hey Jarvis": keep its best score
            elif s >= threshold():
                hits.append((t, s))
                self.cooldown_until = t + 1.5                # one "Hey Jarvis" = one hit
                print(f"   [wake word heard, score {s:.2f}]")
                if self.on_hit:
                    try:
                        self.on_hit(t, s)
                    except Exception as e:
                        log_action("WAKEWORD_ERROR", e)
            elif s >= min(NEAR, self.det.gate if self.det.voice is not None else NEAR) and not self.det.only_mine:
                near.append((t, s))


def heard_between(t0, t1):
    """The best wake word score heard between these times (0 if none)."""
    return max((s for t, s in list(hits) if t0 <= t <= t1), default=0.0)


def nearly_between(t0, t1):
    """The best score of something that only sounded a little like it (0 if none)."""
    return max((s for t, s in list(near) if t0 <= t <= t1), default=0.0)
