"""Personal wake word: teaches "Hey Jarvis" YOUR voice, offline (openWakeWord's custom verifier, scikit-learn).

He records about 8 "Hey Jarvis" and 5 normal sentences (not the wake word). Every recording is checked (loud enough,
not clipped, and for "Hey Jarvis" the normal detector must hear it). A small model is trained on this PC and TESTED
on the recordings before it is switched on; if it does not pass, nothing changes. Then that voice is
heard more easily. With audio.personal_wake_word (my voice only) TV, videos and other people no longer wake him.

Everything stays in data\\wakeword (his voice: never uploaded, not in backups, "Delete my voice recordings" removes
it). The model file is loaded only from there and only if Jarvis made it (its SHA-256 is kept next to it)."""
import glob, hashlib, json, os, pickle, shutil, time, wave
from core import config
from core.config import ROOT

DIR = os.path.join(ROOT, "data", "wakeword")
POS, NEG = os.path.join(DIR, "positive"), os.path.join(DIR, "negative")
MODEL = os.path.join(DIR, "verifier.pkl")
INFO = os.path.join(DIR, "verifier.json")
RATE = 16000
# other sentences, including ones that SOUND like the wake word: they teach it what to refuse
PROMPTS_NEG = ["What's the weather like today?", "Hey Travis, come over here.", "I'm going to the gym later.",
               "Hey Jarvin", "Turn the music down a little.", "Hey service", "Harvest is here", "شو بدنا نعمل اليوم؟"]
NEED_POS, NEED_NEG = 6, 6


def _wav_write(path, samples):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(samples.astype("<i2").tobytes())


def _wav_read(path):
    import numpy as np
    with wave.open(path, "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")


def record(seconds=2.5, device=None):
    """Records from the microphone (16 kHz mono). Returns int16 samples."""
    import numpy as np, sounddevice as sd
    dev = device if device is not None else (config.get("audio.mic_device", None))      # the same microphone he listens with
    a = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16", device=dev)
    sd.wait()
    return a[:, 0].copy()


def quality(samples, wake=True):
    """(ok, why, trimmed). Loud enough, not clipped, speech found; 'Hey Jarvis' must be heard by the normal detector."""
    import numpy as np
    x = samples.astype(np.float32)
    if len(x) < RATE * 0.5:
        return False, "too short", samples
    frame = 320
    energy = np.sqrt(np.convolve(x ** 2, np.ones(frame) / frame, mode="same"))
    peak = np.max(np.abs(x))
    if peak >= 32000:
        return False, "too loud (it clipped): move back a little", samples
    if np.percentile(energy, 95) < 300:
        return False, "too quiet: speak up or move closer to the microphone", samples
    voiced = np.where(energy > max(200, 0.15 * energy.max()))[0]
    a, b = max(0, voiced[0] - int(0.3 * RATE)), min(len(x), voiced[-1] + int(0.3 * RATE))
    trimmed = samples[a:b]
    if wake:
        from core import wakeword
        wakeword.reset()
        pad = np.zeros(int(0.5 * RATE), dtype=np.int16)
        s = wakeword.score(np.concatenate([pad, trimmed, pad]))
        wakeword.reset()
        if s < 0.05:
            return False, ("the detector heard nothing like 'Hey Jarvis' there: say it clearly, as you normally "
                           "would, right after the beep. If this keeps happening, your accent is too different for the detector: close "
                           "this and set Microphone to 'always' in Settings, then he finds his name in your words instead"), samples
    return True, "ok", trimmed


def save_clip(samples, wake=True):
    d = POS if wake else NEG
    os.makedirs(d, exist_ok=True)
    import uuid
    p = os.path.join(d, f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}.wav")   # never overwrites another take
    _wav_write(p, samples)
    return p


def clips():
    return sorted(glob.glob(os.path.join(POS, "*.wav"))), sorted(glob.glob(os.path.join(NEG, "*.wav")))


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _verifier_scores(model_file, wavs, gate=0.1):
    """The trained check's score for each recording (0-1), with the same detector Jarvis uses."""
    import numpy as np
    from openwakeword.model import Model
    from core import wakeword
    name = os.path.splitext(os.path.basename(wakeword.model_path()))[0]
    m = Model(wakeword_models=[wakeword.model_path()], inference_framework="onnx",
              custom_verifier_models={name: model_file}, custom_verifier_threshold=gate)
    out = []
    for w in wavs:
        a = _wav_read(w) if isinstance(w, str) else w
        pad = np.zeros(int(0.5 * RATE), dtype=np.int16)
        a = np.concatenate([pad, a, pad])
        m.reset()
        best = 0.0
        for i in range(0, len(a) - 1280 + 1, 1280):
            best = max(best, max(m.predict(a[i:i + 1280]).values()))
        out.append(best)
    return out


def _features(model, clips, threshold, n):
    import numpy as np
    from openwakeword.custom_verifier_model import get_reference_clip_features
    from core import wakeword
    name = os.path.splitext(os.path.basename(wakeword.model_path()))[0]
    pad = np.zeros(int(0.5 * RATE), dtype=np.int16)
    out = []
    for c in clips:
        a = _wav_read(c) if isinstance(c, str) else c
        model.reset()
        out.append(get_reference_clip_features(np.concatenate([pad, a, pad]), model, name, threshold=threshold, N=n))
    return np.vstack(out)


def train(pos=None, neg=None, out=None, threshold=None):
    """Trains, tests, and only then switches it on. Returns a report dict; raises ValueError with the reason.
    The bar is set from HIS recordings: an accented 'Hey Jarvis' the normal detector scores low still counts, but
    only in his voice (the gate is half his weakest recording)."""
    import contextlib, io, pickle
    import numpy as np
    from openwakeword.model import Model
    from openwakeword.custom_verifier_model import flatten_features
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import FunctionTransformer, StandardScaler
    from core import wakeword
    p_clips, n_clips = clips() if pos is None else (pos, neg)
    if len(p_clips) < NEED_POS or len(n_clips) < NEED_NEG:
        raise ValueError(f"I need at least {NEED_POS} 'Hey Jarvis' and {NEED_NEG} other recordings "
                         f"(I have {len(p_clips)} and {len(n_clips)}).")
    out = out or MODEL
    os.makedirs(os.path.dirname(out), exist_ok=True)
    base = []
    for c in p_clips:
        wakeword.reset()
        a = _wav_read(c) if isinstance(c, str) else c
        base.append(wakeword.score(np.concatenate([np.zeros(8000, np.int16), a, np.zeros(8000, np.int16)])))
    wakeword.reset()
    weakest = float(sorted(base)[len(base) // 5])        # ignore the single worst take
    gate = round(max(0.03, min(0.1, weakest / 2)), 3)      # the normal detector must at least half-hear it
    capture = max(0.02, min(0.5, weakest * 0.8))
    oww = Model(wakeword_models=[wakeword.model_path()], inference_framework="onnx")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        fp = _features(oww, p_clips, capture, 5)
        fn = _features(oww, n_clips, 0.0, 1)
    if fp.shape[0] == 0:
        raise ValueError("The detector could not hear 'Hey Jarvis' in your recordings at all, so a personal check "
                         "cannot help yet. Push-to-talk works for any voice (Settings, Microphone).")
    try:                                                   # scikit-learn 1.10+: alpha = 1/C
        lr = LogisticRegression(max_iter=3000, alpha=10.0, class_weight="balanced", random_state=0)
    except TypeError:
        lr = LogisticRegression(max_iter=3000, C=0.1, class_weight="balanced", random_state=0)
    clf = make_pipeline(FunctionTransformer(flatten_features), StandardScaler(), lr)
    clf.fit(np.vstack([fp, fn]), np.array([1] * len(fp) + [0] * len(fn)))
    tmp = out + ".new"
    pickle.dump(clf, open(tmp, "wb"))
    thr = float(threshold if threshold is not None else config.get("audio.wake_threshold", 0.5))
    ps, ns = _verifier_scores(tmp, p_clips, gate), _verifier_scores(tmp, n_clips, gate)
    hit = sum(s >= thr for s in ps) / len(ps)
    false = sum(s >= thr for s in ns) / len(ns)
    report = {"made": time.strftime("%Y-%m-%d %H:%M"), "positives": len(ps), "negatives": len(ns),
              "heard": round(float(hit), 2), "false": round(float(false), 2), "threshold": thr, "gate": gate,
              "normal_detector_weakest": round(float(weakest), 3)}
    if hit < 0.8 or false > 0.15:
        os.remove(tmp)
        raise ValueError(f"The new model did not pass its test (it heard {hit:.0%} of your 'Hey Jarvis' and wrongly "
                         f"accepted {false:.0%} of the other sentences), so I kept the old setting. Record a few "
                         "more, in your normal voice, in the room where you use Jarvis.")
    os.replace(tmp, out)
    report["sha256"] = _sha(out)
    json.dump(report, open(INFO if out == MODEL else out + ".json", "w"), indent=1)
    return report


def trusted(path=None):
    """Only a model Jarvis trained itself is loaded (pickle files can contain code)."""
    path = path or MODEL
    info_path = INFO if path == MODEL else path + ".json"
    try:
        return os.path.isfile(path) and json.load(open(info_path))["sha256"] == _sha(path)
    except Exception:
        return False


def gate():
    try:
        return float(json.load(open(INFO)).get("gate", 0.1))
    except Exception:
        return 0.1


def active():
    return bool(config.get("audio.personal_wake_word", False)) and trusted()


def status():
    p, n = clips()
    info = {}
    try:
        info = json.load(open(INFO))
    except Exception:
        pass
    return {"recordings": (len(p), len(n)), "trained": trusted(), "on": active(), "report": info}


def delete_all():
    """Removes every recording and the trained model (he asked for it)."""
    from core import wakeword
    if os.path.isdir(DIR):
        shutil.rmtree(DIR)
    config.save_values({"audio.personal_wake_word": False})
    wakeword.unload()
    return True
