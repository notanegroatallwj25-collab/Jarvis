"""Voice: always-on microphone, sentence detection, speech recognition (Whisper, English + Arabic) and speaking.

How it fits together
  microphone -> _callback cuts the sound into sentences -> _recognize_loop (own thread) turns them into text
  -> stop commands are acted on IMMEDIATELY (cancel the task, cut the speech)
  -> everything else goes into a queue that next_text() reads.
  Speaking runs in its own thread too (_tts_loop), so a 'stop' can cut it off at once.

Stopping: every task gets its own fresh cancel signal from new_task(). Saying "stop" or pressing STOP sets it.
Nothing stays switched on afterwards, so the next request always starts clean."""
import array, collections, difflib, glob, io, math, os, queue, re, sys, threading, time
import sounddevice as sd
from core import config, events
from core.logger import log_action

# ---------------------------------------------------------------- shared state
muted = False                         # GUI microphone button
microphone_open = False               # True once he can really hear
last_confidence = 1.0                 # 0-1, how sure the recognizer was about the last sentence
last_language = "en"                  # language of the last sentence ("en" or "ar")
last_alt = ""                         # the other-language reading when the language was unclear
interrupted = threading.Event()       # the CURRENT task's cancel signal (replaced by new_task())
new_speech = threading.Event()        # set when you say something new while he is working on a task
_addenda = collections.deque()        # what you said while he was working (added to the running task)
_task_running = False
_answer_wanted = 0                    # >0 while he waits for your answer to a question (yes/no, ask_user)
answer_time = 0.0                     # when you last answered a permission question
timed_out_at = 0.0                    # when a permission question last got no answer in time
late_yes = None                       # (text, time): a yes that came just after that question gave up
_transcribing = False

STOP_WORDS = (r"(stop|cancel|abort|enough|shut up|be quiet|quiet|silence|hold on|stop it|stop that|that's enough|"
              r"that is enough|never mind|wait|wait wait|wait a second|wait a minute|wait a moment|hang on|one second|"
              r"one moment|just a second|just a moment|a second)")
STOP_RE = re.compile(rf"^(hey )?(jarvis )?(no |oh |no no )?(please )?{STOP_WORDS}( it| that| now| please| jarvis| talking| everything| the task| sir)*( please)?$")
# "Hey driver, stop": his name misheard (24 Dec, twice, he did not stop). One unknown word after 'hey' is taken as the name.
STOP_MISHEARD = re.compile(r"^(?:hey|hi|okay|ok) (?!(?:dont|don|do|never|not|no|cant|can|you|we|they|it|i|the|why|when|please|just|non)\b)[\w']+ "
                           r"(?:please )?(?:stop|cancel|abort|enough|shut up|be quiet)(?: it| that| now| please)*$")
QUIT_NOW = re.compile(r"^(?:hey |ok |okay )?(?:jarvis )?(?:quit|exit|end it|leave it|quit it)(?: it| that| now| please| jarvis)*$")
STOP_AR = {"توقف", "وقف", "اسكت", "خلاص", "بس", "كفى", "اوقف", "أوقف", "قف", "الغاء", "إلغاء", "اسكت يا جارفس", "خلاص يا جارفس",
           "استنى", "استنا", "إستنى", "انتظر", "إنتظر", "لحظة", "لحظه", "ثانية", "استنى شوي", "استنى لحظة", "لا استنى",
           "لا لا استنى", "لا انتظر", "دقيقة"}
NOISE = {"", "you", "the", "uh", "um", "hmm", "huh", "oh", "ah", "so", "bye", "thank you", "thanks", "okay", "ok",
         "thanks for watching", "thank you for watching", "thank you so much for watching", "please subscribe",
         "subtitles by the amara org community", "شكرا", "شكرا للمشاهدة", "اشتركوا في القناة", "اشترك في القناة",
         "ترجمة نانسي قنقر", "موسيقى", "music"}
WAKE = ("jarvis", "jervis", "jarvas", "javis", "jarvi", "charvis", "جارفس", "جارفيس", "جافيس")

# a yes / "you're allowed to use my mouse" said just after the question was already answered (e.g. by the button)
_ANSWER_WORD = (r"(yes|yeah|yep|ok|okay|sure|confirm|confirmed|approve|approved|allow|allowed|go|ahead|do|it|please|"
                r"sir|jarvis|now|so|you|نعم|اه|ايوه|أيوه|تمام|موافق|مسموح|أكد|اكد|تأكيد|أؤكد|اؤكد)")
ANSWER_ONLY = re.compile(r"(?i)^(?=.*(yes|yeah|yep|\bok|okay|sure|confirm|approv|allow|نعم|اه|ايوه|أيوه|تمام|موافق|مسموح|"
                         r"أكد|اكد|تأكيد|أؤكد|اؤكد))\W*(" + _ANSWER_WORD + r"\W*)+$")
LATE_ANSWER = re.compile(r"(?i)" + ANSWER_ONLY.pattern[4:] + r"|^\W*(okay |ok |yes |yeah |now |so )*(yes|yeah|ok|okay|sure|go ahead|do it|approved?\w*|"
                         r"you('re| are) allowed\b.*|you can use my (mouse|keyboard).*|i allow.*|نعم|اه|تمام|موافق|مسموح.*)"
                         r"( please| sir| jarvis| you| go ahead| do it)*\W*$")

CHUNK = 0.05                          # seconds of audio per microphone block
_rate = 16000
_threshold, _noise = 350.0, 100.0
_talking, _buf, _quiet, _loud, _start_t = False, [], 0, 0, 0.0
_pre = collections.deque(maxlen=6)    # 0.3 s of sound before speech started
_utter_q = queue.Queue()              # (pcm bytes, start time, end time)
_heard = collections.deque()          # Heard items waiting to be read
_heard_cv = threading.Condition()
_calibrating = None
_engine, _whisper, _vosk_model, _np = "none", None, None, None
conversation_until = 0.0              # set by the main loop: until then he listens without the wake word
_wake = None                          # wakeword.Listener in listen_mode wake_word
_ptt_down = False                     # push-to-talk key held right now
_ptt_spans = collections.deque(maxlen=20)   # (start, end) of push-to-talk presses
skipped_no_wake = 0                   # sentences never transcribed because there was no wake word (saves power)


def listen_mode():
    """always = every sentence is transcribed (he decides from the words); wake_word = only after 'Hey Jarvis'
    (and during a conversation, a question or while he works); push_to_talk = only while the key is held
    (and 'stop' while he talks)."""
    m = str(config.get("audio.listen_mode", "always")).lower().replace("-", "_").replace(" ", "_")
    return m if m in ("always", "wake_word", "push_to_talk") else "always"


follow_until = 0.0                    # after a bare "Hey Jarvis" (or half a sentence): the next sentence is for him without the name
yes_until = 0.0                       # he just asked something aloud: until then a plain yes / no needs no name
_wake_stopped_at = 0.0                # when "Hey Jarvis" last stopped his work


YES_NO = re.compile(r"(?i)^\W*(?:yes|yeah|yep|sure|ok|okay|no|nope|not now|no thanks|نعم|اه|أيوه|ايوه|أكيد|اكيد|تمام|لا|لأ)(?: (?:please|sir|thanks|شكرا))*\W*$")


def name_only():
    """conversation.mode = wake: he hears only what starts with "Hey Jarvis" (his wish, 24 Dec). Everything else is neither heard,
    answered nor added to a task. Only when he himself asked something and waits, the answer needs no name."""
    return str(config.get("conversation.mode", "open")).lower() == "wake"


def listen_more(seconds):
    """The next sentence belongs to him too (he said only "Hey Jarvis", or stopped in the middle of a sentence)."""
    global follow_until
    follow_until = time.time() + seconds


def _open_ears():
    """Moments when every sentence must be heard whatever the mode: he is talking or working, or waits for an answer."""
    if name_only():
        return _answer_wanted > 0 or time.time() < max(follow_until, yes_until)
    return _speaking.is_set() or _task_running or _answer_wanted > 0 or not _speech_q.empty() \
        or time.time() < conversation_until

class Heard:
    def __init__(self, text, lang, conf, t0, t1, during_speech, alt="", wake=0.0, ptt=False, named=False):
        self.named = named                # passed the "only with his name" rule
        self.text, self.lang, self.conf, self.t0, self.t1, self.during_speech = text, lang, conf, t0, t1, during_speech
        self.alt = alt                    # second reading in the other language, when unsure
        self.wake = wake                  # wake word score heard with this sentence (0 = none)
        self.ptt = ptt                    # said while the push-to-talk key was held

    @property
    def woke(self):
        """Clearly addressed to him without his name in the text: push-to-talk. (A wake word score alone is not
        enough: 'Hey Travis' can score as high as 'Hey Jarvis'. The wake word only switches the recognizer on;
        his name must then be in the words.)"""
        return self.ptt or self.named


# ---------------------------------------------------------------- text helpers
# a model that WRITES tool calls instead of making them ("[actions: click_text() - Clicked ...]", "<thought", "clicktext(")
FAKE_TOOL = re.compile(r"(?i)\[\s*actions?\s*:|\[\s*system record|<\s*/?\s*(thought|tool_call|function)\b|"
                       r"<\s*\|[a-z_]*\|?>?|<\s*/?\s*(start|end)_?(of_?turn|assistant|header|text)?\w*\s*>?|"
                       r"\b(click_?text|browser_click|browser_open|open_app|play_youtube|run_powershell|search_web|"
                       r"chess_move|type_text|press_keys)\s*\(|^\s*\{\s*\"(name|tool|function)\"\s*:")


def fake_tool_text(text):
    """True when an answer contains tool calls written as text (nothing really happened)."""
    return bool(FAKE_TOOL.search(text or ""))


def clean(text):
    """Remove markdown, emojis and hidden thinking so the text can be spoken."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    text = re.sub(r"(?is)<\s*thought\b.*?(</\s*thought\s*>|$)", "", text)          # leaked thinking
    text = re.sub(r"(?is)\[\s*(actions?|system record)\s*:.*?(\]|$)", "", text)     # tool calls written as text
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", text)        # [title](link) -> title
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*#`_>|~]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def address(text):
    """style.address: everything is written with 'sir'; here it becomes 'ma'am', or nothing for people who want neither."""
    how = str(config.get("style.address", "sir")).lower()
    if how == "sir" or "sir" not in text.lower():
        return text
    if how in ("ma'am", "maam", "madam"):
        return re.sub(r"\bSir\b(?=[,.!?]|$)", "Ma'am", re.sub(r"\bsir\b(?=[,.!?]|$)", "ma'am", text))
    text = re.sub(r"^Sir, (\w)", lambda m: m.group(1).upper(), text)
    text = re.sub(r"([.!?]) Sir, (\w)", lambda m: f"{m.group(1)} {m.group(2).upper()}", text)
    return re.sub(r",? [Ss]ir\b(?=[,.!?]|$)", "", text)


def normalize(text):
    t = re.sub(r"[^\w\s']", " ", (text or "").lower())
    return re.sub(r"\s+", " ", t).strip()


# Whisper is given hint words (names, apps) to spell them right; when it is unsure it sometimes "hears" them in
# plain noise ("Spotify, Spotify, Valorant"). These helpers catch that.
_FILLER = {"please", "and", "the", "a", "an", "to", "ok", "okay", "yes", "now", "sir", "jarvis",
           "و", "يا", "من", "في", "على", "حسنا", "جارفس", }
_AR_EN = {"سبوتيفاي": "spotify", "سبوتيفي": "spotify", "سبوتيف": "spotify", "سبوتيفة": "spotify", "فالورانت": "valorant", "يوتيوب": "youtube", "تيفيز": "tevez",
          "جيميل": "gmail", "جوجل": "google", "درايف": "drive", "ديسكورد": "discord", "باوربوينت": "powerpoint"}
_NAMES = {"jarvis", "جارفس"} | set(str(config.get("user_name", "") or "").lower().split())


def _hint_tokens():
    words = set()
    for key in ("audio.hint_words", "audio.hint_words_ar"):
        raw = str(config.get(key, "") or "")
        for w in normalize(raw.replace("،", ",")).split():
            if len(w) > 2 and w not in _NAMES:
                words.add(w)
    return words | set(_AR_EN)


def prompt_echo(text, conf):
    """True when a sentence is only hint words (plus filler) heard with low confidence, or one hint word said
    three times: that is Whisper repeating its hints, not him."""
    tokens = normalize(text).split()
    if not tokens:
        return False
    hints = _hint_tokens()
    hits = [w for w in tokens if w in hints]
    if not hits:
        return False
    rest = [w for w in tokens if w not in hints and w not in _FILLER]
    if not rest and conf < 0.55:
        return True
    return max(hits.count(w) for w in set(hits)) >= 3 and len(set(rest)) <= 1


def alt_is_useful(alt, main_text, main_conf):
    """The other-language reading is shown to the brain only when the main one is unsure AND the other one does not
    bring in hint words (Spotify, Valorant...) that the main reading never had."""
    if not alt or main_conf >= 0.85:
        return False
    main = set(normalize(main_text).split())
    hints = _hint_tokens()
    for w in normalize(alt).split():
        if w in hints and _AR_EN.get(w, w) not in main and w not in main:
            return False
    return not prompt_echo(alt, 0.0)


def is_stop(text):
    n = normalize(text)
    if not n:
        return False
    if n in STOP_AR or n.replace("يا ", "") in STOP_AR:
        return True
    return bool(STOP_RE.match(n) or STOP_MISHEARD.match(n)) and len(n.split()) <= 5


_WAKE_AGAIN = re.compile(r"(?i)^(hey|hi|ok|okay|yo|يا|هي|ها)?[\s,.!]*([^\s,.!?،؟]+)")


_CALLING = {"hey", "hi", "hello", "ok", "okay", "yo", "hay", "he", "oh", "and", "so", "the", "a", "um", "uh", "you", "يا", "هي", "ها", "هاي", "هيا", ""}


def strip_wake(text):
    """'Jarvis, open YouTube' -> ('open YouTube', True)."""
    words = text.split()
    for i, w in enumerate(words[:3]):
        lw = normalize(w)
        if lw in WAKE or difflib.get_close_matches(lw, ["jarvis"], cutoff=0.75):
            rest = " ".join(words[i + 1:]).lstrip(",.!?،؟ ")
            m = _WAKE_AGAIN.match(rest)              # 'Hey Jarvis, hey Jarvis': he called twice (25 Dec: the second one was taken for the request)
            if m and normalize(m.group(2)) in WAKE and (m.group(1) or not rest[m.end():].strip(",.!?،؟ ")):
                return strip_wake(rest)
            before = [x for x in words[:i] if normalize(x) not in _CALLING]
            if not rest and before:                  # 'why, Jarvis?', 'thanks Jarvis': the words are in front of his name (25 Dec: he only said "Yes sir?")
                return " ".join(words[:i]).rstrip(",،. "), True
            return rest, True
    return text, False


def has_arabic(text):
    letters = re.findall(r"[^\W\d_]", text or "")
    return bool(letters) and sum(1 for c in letters if "\u0600" <= c <= "\u06ff") / len(letters) > 0.3


# ---------------------------------------------------------------- task cancel
def new_task():
    """Give the next task a fresh, clear cancel signal. Old stops never leak into a new task."""
    global interrupted, new_speech, _task_running
    interrupted = threading.Event()
    new_speech = threading.Event()
    _addenda.clear()
    _task_running = True
    return interrupted


def task_finished():
    """Anything you said that the task did not pick up becomes the next request."""
    global _task_running
    _task_running = False
    with _heard_cv:
        while _addenda:
            _heard.appendleft(_addenda.pop())
        _heard_cv.notify_all()


def take_addenda():
    """What you said while he was working, oldest first (the brain adds it to the running task)."""
    with _heard_cv:
        items = list(_addenda)
        _addenda.clear()
        new_speech.clear()
    return items


class expect_answer:
    """'with voice.expect_answer():' while waiting for your answer, so it is not taken as an addition to the task."""
    def __enter__(self):
        global _answer_wanted
        _answer_wanted += 1

    def __exit__(self, *exc):
        global _answer_wanted
        _answer_wanted = max(0, _answer_wanted - 1)


def request_stop(reason="button"):
    """Emergency stop: cancel the running task, cut speech, forget sentences queued during the task."""
    interrupted.set()
    stop_speaking()
    with _heard_cv:
        _heard.clear()
        _addenda.clear()
    print(f"   [STOP - {reason}]")
    log_action("STOP", reason)
    events.emit("stopped", reason=reason)


def check_stop():
    """Tools and the brain call this between steps. True = the user wants the task cancelled."""
    return interrupted.is_set()


# ---------------------------------------------------------------- microphone
def _rms(data):
    samples = array.array("h", data)[::2]
    return math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0


def _callback(indata, frames, t, status):
    """Runs for every 0.05 s of microphone sound: cuts the stream into sentences."""
    global _talking, _buf, _quiet, _loud, _start_t, _noise, _threshold
    if muted:
        return
    data = bytes(indata)
    level = _rms(data)
    if _calibrating is not None:
        _calibrating.append(level); return
    mode = listen_mode()
    if mode == "wake_word" and _wake is not None:
        _wake.feed(data, time.time(), _rate, level > max(_noise * 1.8, float(config.get("audio.min_threshold", 300)) * 0.5))
    if mode == "push_to_talk" and not _open_ears():
        if _ptt_down:                                       # record everything while the key is held
            if not _talking:
                _talking, _buf, _loud, _start_t = True, list(_pre), 0, time.time()
            _buf.append(data); _loud += level > _threshold * 0.7
        elif _talking:                                      # key released: the sentence is complete
            if _loud * CHUNK >= 0.15:
                _utter_q.put((b"".join(_buf), _start_t, time.time()))
            _talking, _buf, _quiet = False, [], 0
        else:
            _pre.append(data)
            _noise = 0.995 * _noise + 0.005 * level
            _threshold = max(float(config.get("audio.min_threshold", 300)), _noise * 3)
        return
    end_silence = float(config.get("audio.end_silence", 0.6))
    if level > _threshold:
        if not _talking:
            _talking, _buf, _loud, _start_t = True, list(_pre), 0, time.time()
        _buf.append(data); _quiet = 0; _loud += 1
    elif _talking:
        _buf.append(data); _quiet += 1
    else:
        _pre.append(data)
        _noise = 0.995 * _noise + 0.005 * level            # slowly follow the room noise
        _threshold = max(float(config.get("audio.min_threshold", 300)), _noise * 3)
        return
    if _quiet * CHUNK >= end_silence or len(_buf) * CHUNK > 20:
        if _loud * CHUNK >= 0.2:
            _utter_q.put((b"".join(_buf), _start_t, time.time()))
        _talking, _buf, _quiet = False, [], 0


def user_speaking():
    return _talking


def busy_hearing():
    """You are talking, or what you just said is still being turned into text."""
    return _talking or _transcribing or not _utter_q.empty()


def _real_answer(text, t1):
    """An answer to his question is never his own echo once it goes on after he stopped talking.
    (An echo ends when his voice ends; t1 is when the microphone decided you had finished.)"""
    if not _answer_wanted or not ANSWER_ONLY.search(text) or _speaking.is_set():
        return False
    voice_end = t1 - float(config.get("audio.end_silence", 0.6))
    return voice_end > _speech_ended_at + 0.35


# ---------------------------------------------------------------- recognition
EXTRA_HINTS = ("Claude", "GitHub", "Freefall")       # 'free Claude Pro plan' was heard as 'free cloud pro plan'


def _hints(lang="en"):
    if lang == "ar":
        return config.get("audio.hint_words_ar", "جارفس، يوتيوب، جيميل، جوجل درايف")
    words = str(config.get("audio.hint_words", "Jarvis"))
    return words + "".join(f", {w}" for w in EXTRA_HINTS if w.lower() not in words.lower())


def _decode(audio, lang):
    """One Whisper pass in one language. Returns (text, average log-probability, no-speech probability)."""
    segments, _ = _whisper.transcribe(audio, language=lang, beam_size=int(config.get("audio.beam_size", 3)),
                                      initial_prompt=_hints(lang), condition_on_previous_text=False,
                                      without_timestamps=True, vad_filter=False)
    segs = list(segments)
    if not segs:
        return "", -9.0, 1.0
    avg = sum(s.avg_logprob for s in segs) / len(segs)
    return " ".join(s.text.strip() for s in segs).strip(), avg, segs[0].no_speech_prob


def _whisper_text(pcm):
    """English and Arabic. When the language is unclear (e.g. English with an Arabic accent) both readings are made;
    the more confident one wins and the other is kept in last_alt for the brain to consider."""
    global last_confidence, last_alt
    last_alt = ""
    audio = _np.frombuffer(pcm, dtype=_np.int16).astype(_np.float32) / 32768.0
    if _rate != 16000:
        n = int(len(audio) * 16000 / _rate)
        audio = _np.interp(_np.linspace(0, len(audio) - 1, n), _np.arange(len(audio)), audio).astype(_np.float32)
    langs = [l for l in (config.get("audio.languages", ["en"]) or ["en"])]
    candidates = [langs[0]]
    if len(langs) > 1 and _whisper.model.is_multilingual:
        try:
            _, _, probs = _whisper.detect_language(audio)
            probs = dict(probs)
            ranked = sorted(langs, key=lambda l: probs.get(l, 0.0), reverse=True)
            sure = probs.get(ranked[0], 0.0) >= float(config.get("audio.language_sure", 0.995))
            candidates = ranked[:1] if sure else ranked[:2]
        except Exception:
            candidates = [last_language if last_language in langs else langs[0]]
    readings = []
    for lang in candidates:
        text, avg, nsp = _decode(audio, lang)
        if lang == "ar" and text and not has_arabic(text):
            avg -= 1.0                               # 'Arabic' output in Latin letters = wrong language
        if lang == "en" and has_arabic(text):
            avg -= 1.0
        readings.append((avg + (0.05 if lang == "en" else 0.0), lang, text, nsp))
    readings.sort(reverse=True)
    avg, lang, text, nsp = readings[0]
    if not text or (nsp > 0.6 and avg < -1.0):
        return "", lang
    last_confidence = min(1.0, math.exp(avg))
    if len(readings) > 1:
        other = readings[1][2]
        if other and normalize(other) not in NOISE and normalize(other) != normalize(text) and has_arabic(other) != has_arabic(text) \
                and alt_is_useful(other, text, last_confidence):
            last_alt = other                        # only a genuinely different reading is worth showing the brain
    return text, lang


def _vosk_text(pcm):
    global last_confidence
    import json
    from vosk import KaldiRecognizer
    rec = KaldiRecognizer(_vosk_model, _rate)
    rec.SetWords(True)
    rec.AcceptWaveform(pcm)
    d = json.loads(rec.FinalResult())
    words = d.get("result") or []
    last_confidence = sum(w.get("conf", 1.0) for w in words) / len(words) if words else 1.0
    return d.get("text", ""), "en"


def transcribe(pcm):
    """Sound -> (text, language). Returns ('', lang) for noise."""
    try:
        text, lang = _whisper_text(pcm) if _engine == "whisper" else _vosk_text(pcm)
    except Exception as e:
        print("   [speech recognition error, trying once more]", str(e)[:150])
        try:                                           # GPU hiccups are usually one-off: don't lose the sentence
            time.sleep(0.2)
            text, lang = _whisper_text(pcm) if _engine == "whisper" else _vosk_text(pcm)
        except Exception as e2:
            print("   [speech recognition failed again]", str(e2)[:150])
            return "", last_language
    text = re.sub(r"\s+", " ", text).strip()
    if normalize(text) in NOISE:
        return "", lang
    if prompt_echo(text, last_confidence):
        if config.get("debug.print_heard", True):
            print(f"   [ignored: only hint words, probably noise ({last_confidence:.2f})] {text[:60]}")
        return "", lang
    return text, lang


def _is_echo(text, t0=None):
    """True if the microphone just heard Jarvis's own voice. t0: when the sound began. Only what he was saying at that moment can come back:
    on 25 Dec an answer was thrown away because it used the words of a question he had finished before."""
    n = normalize(text)
    if not n:
        return True
    said_then = list(_recently_said)
    if t0 is not None and _said_log:
        log = [e for e in list(_said_log) if e[2] is None or e[2] >= t0 - 0.6]
        said_then = [e[0] for e in log] + ([" ".join(e[0] for e in log)] if len(log) > 1 else [])
    for said in said_then:
        s = normalize(said)
        if n in s or difflib.SequenceMatcher(None, n, s).ratio() > 0.55:
            return True
        words = set(n.split())
        if len(words) >= 2 and len(words & set(s.split())) / len(words) >= 0.7:
            return True
    return False


def _recognize_loop():
    global last_language, late_yes, _transcribing, skipped_no_wake, follow_until
    while True:
        pcm, t0, t1 = _utter_q.get()
        during = _speaking.is_set() or (time.time() - _speech_ended_at) < 0.4 or t0 < _speech_ended_at
        mode, wake_score, nearly = listen_mode(), 0.0, 0.0
        ptt = mode == "push_to_talk" and any(a - 0.4 <= t0 <= (b or time.time()) + 0.1 for a, b in list(_ptt_spans))
        if mode == "wake_word" and _wake is not None:
            from core import wakeword
            wait_end = time.time() + 4                     # let the detector finish this sentence's sound
            while wakeword.processed_until < t1 - 0.12 and time.time() < wait_end:
                time.sleep(0.02)
            wake_score = wakeword.heard_between(t0 - 1.2, t1 + 0.2)
            nearly = 0.0 if wake_score else wakeword.nearly_between(t0 - 1.2, t1 + 0.2)
            must_name = nearly and not (during and not name_only()) and not _open_ears() and not t0 < follow_until
            if not wake_score and not nearly and not (during and not name_only()) and not _open_ears() and not t0 < follow_until:
                skipped_no_wake += 1
                continue                                   # no "Hey Jarvis": never transcribed (no GPU, no CPU)
        start = time.time()
        _transcribing = True
        try:
            text, lang = transcribe(pcm)
        finally:
            _transcribing = False
        took = time.time() - start
        if not text:
            continue
        if config.get("debug.print_heard", True):
            print(f"   [heard in {took:.2f}s, {lang}, conf {last_confidence:.2f}{', while speaking' if during else ''}] {__import__('core.privacy', fromlist=['x']).spoken(text)}"
                  + (f"   (or: {last_alt})" if last_alt and __import__('core.privacy', fromlist=['x']).log_speech() else ""))
        named = False
        if nearly and must_name:                           # it only sounded a little like "Hey Jarvis": his name must be in the words
            if not strip_wake(text)[1]:
                skipped_no_wake += 1
                print(f"   [not for me: score {nearly:.2f} and no 'Jarvis' in the words]")
                continue
            print(f"   [wake word heard in the words, score only {nearly:.2f}: train your voice in Settings to be heard faster]")
            wake_score = nearly
        if name_only():
            cmd, woke = strip_wake(text)
            # (0.8: 'Hey driver, open ...' is his name misheard; a low score alone may be 'Hey Travis')
            misheard = wake_score >= 0.8 and re.match(r"(?i)^\W*(?:hey|hi|ok|okay|hay|he|هي|ها|هيا|يا)\b", text)
            answer = time.time() < yes_until and YES_NO.match(text)
            named = bool(woke or misheard or ptt or t0 < follow_until or answer)
            if not named and not _answer_wanted:
                skipped_no_wake += 1
                print("   [not for me: no 'Hey Jarvis']")
                continue
            if named:
                follow_until = time.time() + 9 if woke and not cmd else 0.0        # only 'Hey Jarvis': the next sentence counts too
            if QUIT_NOW.match(normalize(text)) and _wake_stopped_at >= t0 - 1.2:
                continue                                   # 'Hey Jarvis, quit' while he worked: that work is stopped, he stays
        if is_stop(text) or (_task_running and QUIT_NOW.match(normalize(text))):       # 'Quit' while he works: stop that work
            if _task_running or _speaking.is_set() or not _speech_q.empty():
                request_stop("voice")
            continue                                   # a bare 'stop' is never a request
        cmd, woke = strip_wake(text)
        if during:
            if _is_echo(text, t0) and not _real_answer(text, t1):
                continue                               # his own voice coming back through the microphone
            if woke or config.get("conversation.barge_in", "voice") == "voice":
                stop_speaking()                        # you started talking: he goes quiet and listens
            else:
                continue
        last_language = lang
        events.emit("heard_raw", text=text, lang=lang, conf=last_confidence)
        if name_only() and _task_running and not _answer_wanted and not interrupted.is_set():
            request_stop("Hey Jarvis")                     # never two things at once: the new request replaces the old one
        if _task_running and not _answer_wanted and not name_only():
            if normalize(text) in NOISE:
                continue
            if time.time() - timed_out_at < 25 and timed_out_at > answer_time and LATE_ANSWER.search(text):
                late_yes = (text, time.time())             # his answer to the question that just gave up on him
                print(f"   [late answer to the question I just asked: I will use it] {__import__('core.privacy', fromlist=['x']).spoken(text)}")
                with _heard_cv:
                    _addenda.append(Heard("(my answer to your last question, it came a little late) " + text,
                                          lang, last_confidence, t0, t1, during, last_alt))
                    new_speech.set()
                continue
            if time.time() - answer_time < 12 and LATE_ANSWER.search(text):
                print(f"   [ignored: you already answered that question] {__import__('core.privacy', fromlist=['x']).spoken(text)}")
                continue
            # you said something while he is working: it is added to the task he is doing (a correction or
            # more detail), and if he is still thinking he starts his thinking again with it
            print(f"   [added to the current task] {__import__('core.privacy', fromlist=['x']).spoken(text)}")
            with _heard_cv:
                _addenda.append(Heard(text, lang, last_confidence, t0, t1, during, last_alt))
                new_speech.set()
            continue
        if not during and (_speaking.is_set() or not _speech_q.empty()) and not _answer_wanted \
                and (woke or config.get("conversation.barge_in", "voice") == "voice"):
            stop_speaking()     # he said it just before a long answer began: it waited for the whole answer (28 s, 24 Dec)
        with _heard_cv:
            _heard.append(Heard(text, lang, last_confidence, t0, t1, during, last_alt, wake_score, ptt, named))
            while len(_heard) > 8:
                _heard.popleft()
            _heard_cv.notify_all()


def next_heard(timeout=0.2, after=0.0):
    """Next sentence you said (a Heard object), or None. 'after' skips sentences that started earlier."""
    end = time.time() + timeout
    with _heard_cv:
        while True:
            while _heard:
                h = _heard.popleft()
                if h.t0 >= after:
                    return h
            left = end - time.time()
            if left <= 0:
                return None
            _heard_cv.wait(left)


def put_back(text):
    """A sentence that turned out to be a new request, not an answer."""
    with _heard_cv:
        _heard.appendleft(Heard(text, last_language, last_confidence, time.time(), time.time(), False, named=True))
        _heard_cv.notify_all()


def next_text(timeout=0.2, after=0.0):
    h = next_heard(timeout, after)
    if h:
        global last_confidence, last_language
        last_confidence, last_language = h.conf, h.lang
        return h.text
    return ""


def listen_once(seconds=8, after=None):
    """Wait for one spoken answer (questions and confirmations). Only counts speech that started after the question."""
    after = time.time() if after is None else after
    end = time.time() + seconds
    with expect_answer():
        while time.time() < end or _talking:
            if interrupted.is_set():
                return ""
            text = next_text(0.2, after)
            if text:
                return text
    return ""


def ask(question, seconds=20, lang=None):
    """Ask him something and wait for the answer: spoken, or typed in the window, on the phone or in the terminal.
    '' = no answer (or he said stop)."""
    asked = time.time()                                # an answer given while the question is still spoken counts too
    with expect_answer():
        say(question, wait=False, lang=lang)
        end = None
        while not interrupted.is_set():
            try:
                typed = events.typed.get_nowait().strip()
            except queue.Empty:
                typed = ""
            if typed:
                stop_speaking()
                events.emit("heard", text=typed)
                return "" if is_stop(typed) else strip_wake(typed)[0]
            text = next_text(0.1, after=asked)
            if text:
                events.emit("heard", text=text)
                return strip_wake(text)[0] or text
            if _speaking.is_set() or not _speech_q.empty():
                end = None                             # the time starts when the question has been said
                continue
            end = end or time.time() + seconds
            if time.time() >= end and not busy_hearing():
                break
    return ""


# ---------------------------------------------------------------- speaking
_speech_q = queue.Queue()             # (text, lang, done_event, audio future, group)
_now_group = [""]                     # the group of what he is saying now ("chess": a newer move replaces it)
_speaking = threading.Event()
_cut = threading.Event()
_speech_ended_at = 0.0
first_sound_at = 0.0                  # when the last sentence actually started playing (for timing tests)
_recently_said = collections.deque(maxlen=4)
_said_log = collections.deque(maxlen=12)       # [sentence, when its sound began, when it ended (None = now)]
_sapi = None
_tts_engine = "sapi"
_edge = None
_edge_fail_until = 0.0
_pool = None


def _init_tts():
    """Choose the speaking engine once, before anything is said."""
    global _tts_engine, _edge, _pool
    from concurrent.futures import ThreadPoolExecutor
    _pool = ThreadPoolExecutor(3, thread_name_prefix="tts-fetch")
    if config.get("audio.tts_engine", "edge") == "edge":
        try:
            import edge_tts, av  # noqa: F401
            _edge, _tts_engine = edge_tts, "edge"
        except Exception as e:
            print("   [edge-tts not installed, using the Windows voice]", str(e)[:80])


def stop_speaking():
    _cut.set()
    while True:
        try:
            _, _, done, fut, _ = _speech_q.get_nowait()
            if fut is not None:
                fut.cancel()
            done.set()
        except queue.Empty:
            break
    try:
        if _sapi is not None:
            _sapi.Speak("", 2)                          # 2 = purge: stop now
    except Exception:
        pass


_tts_cache = {}                        # (voice, rate, text) -> samples: repeated lines need no download


def _replace_group(group):
    """A newer line of the same kind makes the older ones pointless: waiting ones are dropped, the current one is cut."""
    keep = []
    while True:
        try:
            item = _speech_q.get_nowait()
        except queue.Empty:
            break
        if item[4] == group:
            if item[3] is not None:
                item[3].cancel()
            item[2].set()
        else:
            keep.append(item)
    for item in keep:
        _speech_q.put(item)
    if _now_group[0] == group:
        _cut.set()


def _edge_audio(text, lang, timeout=6):
    """Download speech from Microsoft's free neural voices. Returns (int16 samples, rate) or raises."""
    import asyncio
    voice_name = config.get("audio.tts_voice_ar" if lang == "ar" else "audio.tts_voice_en",
                            "ar-SA-HamedNeural" if lang == "ar" else "en-GB-RyanNeural")
    rate = config.get("audio.tts_rate", "+5%")
    key = (voice_name, rate, text)
    if key in _tts_cache:
        return _tts_cache[key], 24000

    async def fetch():
        out = bytearray()
        try:
            comm = _edge.Communicate(text, voice_name, rate=rate, connect_timeout=5, receive_timeout=8, max_retries=0)
        except TypeError:                                   # an older edge-tts without these options
            comm = _edge.Communicate(text, voice_name, rate=rate)
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                out += chunk["data"]
        if not out:
            raise RuntimeError("no audio returned")
        return bytes(out)

    async def hedged():
        """A download that stalls (common with this free service) gets a second one alongside it after a few
        seconds; the first that finishes wins. Saves the long silences before the Windows voice took over."""
        tasks = {asyncio.ensure_future(fetch())}
        done, _ = await asyncio.wait(tasks, timeout=float(config.get("audio.tts_hedge_seconds", 1.8)))
        last_error = None
        if not done:
            tasks.add(asyncio.ensure_future(fetch()))
        while tasks:
            done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t.exception() is None:
                    for other in tasks:
                        other.cancel()
                    return t.result()
                last_error = t.exception()
        raise last_error or RuntimeError("no audio returned")

    mp3 = asyncio.run(asyncio.wait_for(hedged(), timeout=timeout))
    if not mp3:
        raise RuntimeError("no audio returned")
    import av
    container = av.open(io.BytesIO(mp3))
    resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
    pcm = bytearray()
    for frame in container.decode(audio=0):
        for f in resampler.resample(frame):
            pcm += bytes(f.planes[0])[: f.samples * 2]
    for f in resampler.resample(None):
        pcm += bytes(f.planes[0])[: f.samples * 2]
    samples = _np.frombuffer(bytes(pcm), dtype=_np.int16)
    if len(text) <= 200:
        if len(_tts_cache) > 300:
            _tts_cache.pop(next(iter(_tts_cache)))
        _tts_cache[key] = samples
    return samples, 24000


class _Live:
    """Speech that is still downloading: playing starts with the first piece instead of after the last one."""
    def __init__(self):
        self.pcm, self.done, self.ready, self.error = bytearray(), threading.Event(), threading.Event(), None
        self.dropped, self.last = False, time.time()

    def add(self, pcm):
        self.pcm += pcm
        self.last = time.time()
        if len(self.pcm) >= 24000 * 2 * 0.25:              # a quarter of a second in hand: no gaps while playing
            self.ready.set()

    def finish(self, error=None):
        self.error = error
        self.done.set(); self.ready.set()


def _edge_live(text, lang, timeout=6):
    """Like _edge_audio, but returns as soon as the first sound is here. (samples or _Live, rate), or raises."""
    voice_name = config.get("audio.tts_voice_ar" if lang == "ar" else "audio.tts_voice_en",
                            "ar-SA-HamedNeural" if lang == "ar" else "en-GB-RyanNeural")
    rate = config.get("audio.tts_rate", "+5%")
    key = (voice_name, rate, text)
    if key in _tts_cache:
        return _tts_cache[key], 24000
    live, winner = _Live(), []

    def run():
        import asyncio, av

        async def fetch(me):
            codec = av.CodecContext.create("mp3", "r")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)

            def decoded(packets):
                for p in packets:
                    for frame in codec.decode(p):
                        for f in resampler.resample(frame):
                            live.add(bytes(f.planes[0])[: f.samples * 2])
            comm = _edge.Communicate(text, voice_name, rate=rate, connect_timeout=5, receive_timeout=6)
            async for chunk in comm.stream():
                if live.dropped or (winner and winner[0] != me):
                    return False
                if chunk.get("type") == "audio":
                    if not winner:
                        winner.append(me)
                    decoded(codec.parse(chunk["data"]))
            if winner and winner[0] == me:
                decoded(codec.parse(b"")); decoded([None])
                return True
            raise RuntimeError("no audio returned")

        async def race():
            """A download that stalls (common with this free service) gets a second one beside it; first sound wins."""
            tasks, error = {asyncio.ensure_future(fetch(1))}, None
            done, _ = await asyncio.wait(tasks, timeout=float(config.get("audio.tts_hedge_seconds", 1.8)))
            if not done and not winner:
                tasks.add(asyncio.ensure_future(fetch(2)))
            while tasks:
                done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    if t.exception() is None and t.result():
                        for other in tasks:
                            other.cancel()
                        return
                    error = t.exception() or error
            raise error or RuntimeError("no audio returned")
        try:
            asyncio.run(race())
            if len(text) <= 200 and live.pcm and not live.dropped:
                if len(_tts_cache) > 300:
                    _tts_cache.pop(next(iter(_tts_cache)))
                _tts_cache[key] = _np.frombuffer(bytes(live.pcm), dtype=_np.int16)
            live.finish()
        except Exception as e:
            live.finish(e)
    threading.Thread(target=run, daemon=True, name="tts-live").start()
    if not live.ready.wait(timeout):
        live.dropped = True
        raise TimeoutError("the voice service did not answer in time")
    if not live.pcm:
        raise live.error or RuntimeError("no audio returned")
    return live, 24000


def _pick_sapi_voice(sapi):
    """The Windows stand-in voice should sound like the chosen neural one (male Ryan -> David, not Zira)."""
    name = str(config.get("audio.tts_voice_en", "en-GB-RyanNeural"))
    female = any(f in name for f in ("Jenny", "Aria", "Sonia", "Libby", "Natasha", "Emma", "Ava", "Michelle", "Clara"))
    want = ("Zira", "Hazel", "Susan") if female else ("David", "George", "Mark")
    try:
        voices = sapi.GetVoices()
        for w in want:
            for i in range(voices.Count):
                if w in voices.Item(i).GetDescription():
                    sapi.Voice = voices.Item(i)
                    return voices.Item(i).GetDescription()
    except Exception:
        pass
    return ""


def volume():
    """Speech volume 0-150 % (audio.tts_volume), applied to the sound itself."""
    try:
        return max(0.0, min(1.5, float(config.get("audio.tts_volume", 100)) / 100))
    except (TypeError, ValueError):
        return 1.0


class Softener:
    """Turns speech into a whisper while it plays: the tone of the vocal cords is replaced by breath, the shape of every
    sound (what makes words understandable) stays. Tested with the speech recognizer: understood as well as before."""
    N, HOP, BREATH = 1024, 256, 0.9

    def __init__(self, rate=24000):
        self.win = _np.hanning(self.N + 1)[:self.N].astype(_np.float32)
        self.tilt = _np.clip(_np.fft.rfftfreq(self.N, 1 / rate) / 900, 0.25, 1.0)     # less rumble
        self.scale = self.HOP / float((self.win ** 2).sum())
        self.noise = 1.3 / math.sqrt(float((self.win ** 2).sum()))
        self.rng = _np.random.default_rng(1)
        self.inp, self.out = _np.zeros(self.N - self.HOP, _np.float32), _np.zeros(self.N, _np.float32)
        self.skip = self.N - self.HOP                   # the first pieces are only the silence put in front

    def add(self, samples):
        """int16 samples in, the finished int16 samples out (about 40 ms behind)."""
        self.inp = _np.concatenate([self.inp, _np.asarray(samples, dtype=_np.float32)])
        done = []
        while len(self.inp) >= self.N:
            spec = _np.fft.rfft(self.inp[:self.N] * self.win)
            cep = _np.fft.irfft(_np.log(_np.abs(spec) + 1e-3))
            cep[40:-40] = 0                             # only the smooth outline: which sound it is, not its tone
            outline = _np.exp(_np.fft.rfft(cep).real)
            breath = _np.fft.rfft(self.rng.standard_normal(self.N) * self.win) * self.noise
            mixed = (1 - self.BREATH) * spec + self.BREATH * outline * breath * self.tilt
            self.out += (_np.fft.irfft(mixed) * self.win * self.scale).astype(_np.float32)
            done.append(self.out[:self.HOP].copy())
            self.out = _np.concatenate([self.out[self.HOP:], _np.zeros(self.HOP, _np.float32)])
            self.inp = self.inp[self.HOP:]
        y = _np.concatenate(done) if done else _np.zeros(0, _np.float32)
        cut = min(self.skip, len(y))
        self.skip -= cut
        return _np.clip(y[cut:], -32768, 32767).astype(_np.int16)

    def rest(self):
        return self.add(_np.zeros(self.N, _np.float32))


def _soft(samples, rate):
    """The whispered version of a sentence, also while it is still downloading."""
    s = Softener(rate)
    if not isinstance(samples, _Live):
        return _np.concatenate([s.add(samples), s.rest()])
    out = _Live()

    def run():
        pos, error = 0, None
        try:
            while not out.dropped:
                ended = samples.done.is_set()            # (read first: nothing is added after it)
                piece = bytes(samples.pcm[pos: len(samples.pcm) // 2 * 2])
                pos += len(piece)
                if piece:
                    out.add(s.add(_np.frombuffer(piece, dtype=_np.int16)).tobytes())
                elif ended or time.time() - samples.last > 3:
                    out.add(s.rest().tobytes())
                    break
                else:
                    time.sleep(0.01)
        except Exception as e:
            error = e
        samples.dropped = samples.dropped or out.dropped
        out.finish(error or samples.error)
    threading.Thread(target=run, daemon=True, name="whisper voice").start()
    out.ready.wait(3)
    return out


def _play(samples, rate):
    """Play sound, but stop the moment _cut is set."""
    global first_sound_at
    v = volume()
    if config.get("audio.tts_style", "normal") == "whisper" and _np is not None:
        samples = _soft(samples, rate)
    if isinstance(samples, _Live):
        return _play_live(samples, rate, v)
    if abs(v - 1.0) > 0.01 and _np is not None:
        samples = _np.clip(samples.astype(_np.float32) * v, -32768, 32767).astype(_np.int16)
    pos = [0]
    finished = threading.Event()

    def cb(outdata, frames, t, status):
        global first_sound_at
        if _cut.is_set():
            outdata[:] = b"\x00" * len(outdata); raise sd.CallbackStop()
        if pos[0] == 0:
            first_sound_at = time.time()
        chunk = samples[pos[0]: pos[0] + frames]
        outdata[: len(chunk) * 2] = chunk.tobytes()
        if len(chunk) < frames:
            outdata[len(chunk) * 2:] = b"\x00" * ((frames - len(chunk)) * 2)
            raise sd.CallbackStop()
        pos[0] += frames

    out_dev = config.get("audio.output_device", None)
    with sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", callback=cb, device=out_dev,
                            finished_callback=finished.set, latency="low"):
        while not finished.wait(0.03):
            if _cut.is_set():
                break


def _play_live(live, rate, v):
    """Play speech while the rest of it is still arriving."""
    global first_sound_at
    pos, finished = [0], threading.Event()

    def cb(outdata, frames, t, status):
        global first_sound_at
        want, ended = frames * 2, live.done.is_set()       # (read 'ended' first: nothing is added after it)
        if _cut.is_set():
            outdata[:] = b"\x00" * want; raise sd.CallbackStop()
        if pos[0] == 0:
            first_sound_at = time.time()
        chunk = bytes(live.pcm[pos[0]: pos[0] + want])
        pos[0] += len(chunk)
        if abs(v - 1.0) > 0.01 and chunk:
            chunk = _np.clip(_np.frombuffer(chunk, dtype=_np.int16).astype(_np.float32) * v, -32768, 32767)\
                .astype(_np.int16).tobytes()
        outdata[:] = chunk + b"\x00" * (want - len(chunk))
        if len(chunk) < want and (ended or time.time() - live.last > 3):       # the end, or the download died
            raise sd.CallbackStop()
    with sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", callback=cb,
                            device=config.get("audio.output_device", None), finished_callback=finished.set, latency="low"):
        while not finished.wait(0.03):
            if _cut.is_set():
                live.dropped = True
                break


def _speak_sapi(text):
    global first_sound_at
    first_sound_at = time.time()
    _sapi.Volume = int(min(100, round(volume() * 100)))  # the stand-in voice too: it always spoke at full volume before
    _sapi.Speak(text, 1)                                # 1 = in the background
    while not _sapi.WaitUntilDone(30):
        if _cut.is_set():
            _sapi.Speak("", 2)
            break


_edge_failures = 0


def _tts_loop():
    global _sapi, _speech_ended_at, _edge_fail_until, _edge_failures
    import pythoncom, win32com.client
    pythoncom.CoInitialize()
    try:
        _sapi = win32com.client.Dispatch("SAPI.SpVoice")
        _sapi.Rate = int(config.get("audio.sapi_rate", 1))
        _pick_sapi_voice(_sapi)
    except Exception as e:
        print("   [Windows voice unavailable]", e)
    while True:
        text, lang, done, fut, group = _speech_q.get()
        _cut.clear()
        _now_group[0] = group
        asked = time.time()
        _speaking.set()
        now_said = [text, asked, None]
        _said_log.append(now_said)
        events.emit("state", value="speaking")
        try:
            played = False
            if fut is not None:
                while not fut.done() and not _cut.is_set():     # a 'stop' works even while the voice downloads
                    time.sleep(0.02)
                if not _cut.is_set():
                    try:
                        try:
                            samples, rate = fut.result(timeout=0.5)
                        except Exception as first:
                            # it failed at once: try again. It hung for seconds: no more waiting, the Windows voice
                            # says it (Arabic has no Windows voice, so there it is always tried again)
                            if _cut.is_set() or (time.time() - asked > 2.5 and lang != "ar"):
                                raise
                            print(f"   [neural voice hiccup ({type(first).__name__}), trying again]")
                            samples, rate = _edge_live(text, lang, timeout=6)     # once more, same voice
                        if not _cut.is_set():
                            _play(samples, rate)
                        played = True
                        _edge_failures = 0
                    except Exception as e:
                        _edge_failures += 1             # only this sentence uses the Windows voice ...
                        if _edge_failures >= 3:         # ... unless the internet seems really down
                            _edge_fail_until = time.time() + 45
                        print(f"   [neural voice failed ({type(e).__name__}: {str(e)[:80]}), Windows voice for this "
                              f"sentence{' (trying the neural voice again in 45 s)' if _edge_failures >= 3 else ''}]")
            if not played and _sapi is not None and not _cut.is_set():
                if lang == "ar":
                    print("   [no Arabic Windows voice installed - text shown only]")
                else:
                    _speak_sapi(text)
        except Exception as e:
            print("   [speech error]", str(e)[:120])
        finally:
            _speech_ended_at = now_said[2] = time.time()
            _now_group[0] = ""
            done.set()
            if _speech_q.empty():
                _speaking.clear()
                events.emit("state", value="listening")


_SPLIT = re.compile(r"(?<=[.!?؟])\s+")


def say(text, wait=True, lang=None, show=True, group=""):
    """Speak text. Long text is split into sentences that are prepared in parallel, so speech starts sooner.
    Cut off by 'stop', the STOP button, or (barge_in: voice) you starting to talk.
    show=False: only spoken ("Say again"), no new message in the chat.
    group: a new line of the same group replaces older ones that are waiting or being said (chess moves)."""
    text = address(clean(text))
    if not text:
        return
    lang = lang or ("ar" if has_arabic(text) else "en")
    waited = time.time()
    while not group and _talking and time.time() - waited < 2.0:      # don't talk over you
        time.sleep(0.05)
    print("JARVIS:", text)
    if show:
        events.emit("said", text=text)
    _recently_said.append(text)
    if "--quiet" in sys.argv or _pool is None:
        return
    from core import clips
    if group:
        _replace_group(group)
    pieces = clips.chess_parts(text) if group == "chess" else [text]
    ready = clips.together(pieces, lang) if pieces and _tts_engine == "edge" else None
    if ready is not None:                               # on this PC already: no download, it plays at once
        from concurrent.futures import Future
        last, fut = threading.Event(), Future()
        fut.set_result((ready, 24000))
        _speech_q.put((text, lang, last, fut, group))
        while wait and not last.wait(0.05):
            pass
        return
    parts = [p for p in _SPLIT.split(text) if p.strip()] if len(text) > 90 else [text]
    last = None
    for part in parts:
        last = threading.Event()
        fut = None
        if _tts_engine == "edge" and time.time() > _edge_fail_until:
            fut = _pool.submit(_edge_live, part, lang)
        _speech_q.put((part, lang, last, fut, group))
    if wait and last is not None:
        while not last.wait(0.05):
            pass


def wait_speech(timeout=60):
    end = time.time() + timeout
    while (_speaking.is_set() or not _speech_q.empty()) and time.time() < end:
        time.sleep(0.05)


class SentenceStream:
    """Feed it text as the model writes it; it speaks each sentence as soon as the sentence is complete."""
    END = re.compile(r"(.+?[.!?؟。](?=\s|$)|.+?[;:](?=\s))", re.S)

    def __init__(self, max_live=None):
        """max_live: how many sentences may be spoken while the model is still writing. The rest waits until it is
        clear whether this is the final answer (spoken) or just notes before using a tool (not spoken)."""
        self.buf, self.spoken, self.shown = "", [], False
        self.max_live, self.held = max_live, []
        self.fake = False            # the model wrote tool calls as text: nothing from there on is spoken

    def feed(self, piece):
        self.buf += piece
        while True:
            m = self.END.match(self.buf)
            if not m or len(m.group(1).strip()) < 12 and len(self.buf) < 60:
                break
            sentence, self.buf = m.group(1).strip(), self.buf[m.end():]
            self._out(sentence)

    def _out(self, sentence):
        if self.fake or fake_tool_text(sentence):
            self.fake = True
            return
        s = clean(sentence)
        if not s or interrupted.is_set():
            return
        if self.max_live is not None and len(self.spoken) >= self.max_live:
            self.held.append(s)
            return
        self.spoken.append(s)
        say(s, wait=False)

    def finish(self, flush=True):
        """flush=False: drop the held sentences (they were notes before a tool call, not an answer)."""
        if self.buf.strip():
            self._out(self.buf.strip())
        self.buf = ""
        if flush and self.held and not interrupted.is_set():
            say(" ".join(self.held), wait=False)
            self.spoken.extend(self.held)
        self.held = []
        return " ".join(self.spoken)


# ---------------------------------------------------------------- start-up
def _add_nvidia_dlls():
    """Let Whisper find the CUDA DLLs installed by the nvidia-cublas-cu12 / nvidia-cudnn-cu12 pip packages."""
    for folder in glob.glob(os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "*", "bin")):
        os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
        try:
            os.add_dll_directory(folder)
        except Exception:
            pass


def _whisper_tries():
    """(model, device, number type) in the order to try. A PC without an NVIDIA card never downloads the big model."""
    device, tries = config.get("audio.whisper_device", "auto"), []
    if device in ("auto", "cuda"):
        try:
            _add_nvidia_dlls()
            import ctranslate2
            cards = ctranslate2.get_cuda_device_count()
        except Exception:
            cards = 0
        if cards or device == "cuda":
            tries.append((config.get("audio.whisper_model_gpu", "large-v3-turbo"), "cuda", "float16"))
    if device in ("auto", "cpu") or not tries:
        tries.append((config.get("audio.whisper_model_cpu", "small"), "cpu", "int8"))
    return tries


def needs_download():
    """True when the speech recognizer still has to be downloaded (first start)."""
    if config.get("audio.engine", "whisper") != "whisper" or not config.get("audio.microphone", True):
        return False
    try:
        from faster_whisper.utils import download_model
        download_model(_whisper_tries()[0][0], local_files_only=True)
        return False
    except ImportError:
        return False
    except Exception:
        return True


def load_whisper():
    """Load Whisper on the GPU if possible, otherwise on the CPU. Returns a description string."""
    global _whisper, _engine, _np
    import numpy
    _np = numpy
    from faster_whisper import WhisperModel
    for name, dev, ctype in _whisper_tries():
        try:
            if dev == "cuda":
                _add_nvidia_dlls()
            t = time.time()
            print(f"Loading Whisper '{name}' on {dev} (the first time downloads the model)...")
            from faster_whisper.utils import download_model
            try:                                   # the downloaded copy: no internet check (it can hang at boot)
                path = download_model(name, local_files_only=True)
            except Exception:
                path = download_model(name)        # first time only: download it
            t_find = time.time()
            model = WhisperModel(path, device=dev, compute_type=ctype)
            t_load = time.time()
            list(model.transcribe(numpy.zeros(16000, dtype=numpy.float32), language="en")[0])   # warm-up
            _whisper, _engine = model, "whisper"
            print(f"   [Whisper: find {t_find - t:.1f}s, load {t_load - t_find:.1f}s, warm-up {time.time() - t_load:.1f}s]")
            return f"Whisper {name} on {dev} ({time.time() - t:.0f}s to load)"
        except Exception as e:
            print(f"   [Whisper on {dev} failed: {str(e)[:160]}]")
    return None


class NoMicrophone(Exception):
    """He cannot listen (no microphone, or no speech recognizer): Jarvis goes on with typing."""


def start():
    """Load the recognizer, open the microphone, measure room noise, start the speaking thread."""
    global _rate, _threshold, _noise, _calibrating, _vosk_model, _engine, _np, microphone_open
    import numpy
    _np = numpy
    _init_tts()
    threading.Thread(target=_tts_loop, daemon=True, name="tts").start()
    start_esc_stop()
    if not config.get("audio.microphone", True):
        raise NoMicrophone("the microphone is switched off in Settings")
    device = config.get("audio.mic_device", None)
    try:
        own_rate = int(sd.query_devices(device, "input")["default_samplerate"])
    except Exception:
        raise NoMicrophone("no microphone is connected" if device is None else "the microphone chosen in config.yaml (audio.mic_device) is not there") from None
    desc = None
    if config.get("audio.engine", "whisper") == "whisper":
        try:
            desc = load_whisper()
        except Exception as e:
            print("   [Whisper is not installed]", str(e)[:100])
    if not desc:
        path = str(config.get("audio.vosk_model_path") or "")
        if not os.path.isdir(path):
            raise NoMicrophone("the speech recognizer could not be loaded (the first start needs internet to download it)")
        from vosk import Model
        _vosk_model = Model(path)
        _engine, desc = "vosk", "Vosk (English only, less accurate)"
    stream = None
    for rate in (16000, own_rate):
        try:
            stream = sd.RawInputStream(samplerate=rate, blocksize=int(rate * CHUNK), device=device,
                                       dtype="int16", channels=1, callback=_callback)
            _rate = rate
            break
        except Exception:
            stream = None
    if stream is None:
        raise NoMicrophone("Windows does not let me open the microphone. Allow it in Windows Settings, Privacy, Microphone, for desktop apps")
    _calibrating = []
    stream.start()
    time.sleep(1.0)                                    # stay quiet: measuring room noise
    levels, _calibrating = _calibrating, None
    _noise = sorted(levels)[len(levels) // 2] if levels else 100.0
    _threshold = max(float(config.get("audio.min_threshold", 300)), _noise * 3)
    threading.Thread(target=_recognize_loop, daemon=True, name="recognizer").start()
    start_listen_mode()
    print(f"Microphone ready: {desc}, {_rate} Hz, noise {_noise:.0f}, speech threshold {_threshold:.0f}. Voice: {_tts_engine}.")
    log_action("VOICE", desc)
    microphone_open = True
    events.emit("mic")
    return stream


def start_speaker_only():
    """Text mode: no microphone, but he still speaks (add --quiet to the command line to stay silent)."""
    global _np
    import numpy
    _np = numpy
    start_esc_stop()
    if "--quiet" in sys.argv:
        print("   [quiet: replies are printed, not spoken]")
        return
    _init_tts()
    threading.Thread(target=_tts_loop, daemon=True, name="tts").start()


# ---------------------------------------------------------------- wake word and push-to-talk
VK = {**{f"f{i}": 0x6F + i for i in range(1, 25)}, "capslock": 0x14, "scrolllock": 0x91, "pause": 0x13,
      "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "rightctrl": 0xA3,
      "rightalt": 0xA5, "rightshift": 0xA1, "mouse4": 0x05, "mouse5": 0x06, "xbutton1": 0x05, "xbutton2": 0x06,
      "numpad0": 0x60, "space": 0x20, "`": 0xC0, "backquote": 0xC0,
      **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}}


def ptt_key():
    k = str(config.get("audio.push_to_talk_key", "f8")).lower().replace(" ", "").replace("_", "")
    if k not in VK:
        raise ValueError(f"unknown push-to-talk key '{k}'. Use one of: F1-F24, mouse4, mouse5, capslock, "
                         "scrolllock, pause, rightctrl, rightalt, a letter or a digit.")
    return VK[k]


def _ptt_loop():
    """Polls the key 50 times a second (Windows GetAsyncKeyState: works while games or other apps are in front)."""
    global _ptt_down
    import ctypes
    get = ctypes.windll.user32.GetAsyncKeyState
    pressed_at = 0.0
    while True:
        try:
            down = bool(get(ptt_key()) & 0x8000) and listen_mode() == "push_to_talk"
        except Exception:
            down = False
        if down and not _ptt_down:
            pressed_at = time.time()
            _ptt_spans.append((pressed_at, 0.0))
            if _speaking.is_set():
                stop_speaking()                           # pressing the key also interrupts him
            events.emit("state", value="listening")
        elif not down and _ptt_down:
            if _ptt_spans and _ptt_spans[-1][1] == 0.0:
                _ptt_spans[-1] = (_ptt_spans[-1][0], time.time())
        _ptt_down = down
        time.sleep(0.02)


_own_esc_until = 0.0


def own_esc(seconds=1.5):
    """Jarvis presses Esc himself: that is not the user asking him to stop."""
    global _own_esc_until
    _own_esc_until = time.time() + seconds


class EscTwice:
    """Esc pressed twice within a second while he works = stop, also when the voice is not heard (music, a game)."""
    def __init__(self):
        self.was_down, self.last = False, 0.0

    def feed(self, down, now, working):
        """True exactly when he should stop."""
        pressed, self.was_down = down and not self.was_down, down
        if not pressed or not working or now < _own_esc_until:
            return False
        twice, self.last = now - self.last <= 1.0, now
        if twice:
            self.last = 0.0
        return twice


def _esc_loop():
    import ctypes
    get, esc = ctypes.windll.user32.GetAsyncKeyState, EscTwice()
    while True:
        if esc.feed(bool(get(0x1B) & 0x8000), time.time(), _task_running) and config.get("audio.esc_stops", True):
            request_stop("Esc twice")
        time.sleep(0.02)


def start_esc_stop():
    if "esc" not in _listen_started:
        _listen_started.add("esc")
        threading.Thread(target=_esc_loop, daemon=True, name="esc twice").start()


def _on_wake(t, score):
    """The moment "Hey Jarvis" is heard, before he even finishes the sentence: work and talking stop, and he listens."""
    global _wake_stopped_at
    if _speaking.is_set() and any(re.search(r"(?i)\b(hey|say|hi),? \W*(hey )?jarvis", s) for s in list(_recently_said)[-3:]):
        return                                             # his own voice said it ("say 'Hey Jarvis'")
    if name_only() and not _answer_wanted and (_task_running or _speaking.is_set() or not _speech_q.empty()):
        _wake_stopped_at = time.time()
        request_stop("Hey Jarvis")
    events.emit("wake", score=score)
    if config.get("audio.wake_sound", True) and not _speaking.is_set():
        threading.Thread(target=_wake_chime, daemon=True).start()


def _wake_chime():
    try:
        rate = 24000
        tt = _np.linspace(0, 0.12, int(rate * 0.12), False)
        tone = (0.18 * min(1.0, volume()) * _np.sin(2 * _np.pi * 990 * tt) * _np.exp(-18 * tt)).astype(_np.float32)
        sd.play(tone, rate, device=config.get("audio.output_device", None))
    except Exception:
        pass


_listen_started = set()


def start_listen_mode():
    """Start what the chosen listening mode needs (safe to call again after the setting changes)."""
    global _wake
    mode = listen_mode()
    if mode == "wake_word" and _wake is None:
        try:
            from core import wakeword
            _wake = wakeword.Listener(on_hit=_on_wake)
            print("   [wake word ready: say 'Hey Jarvis' (offline)]")
        except Exception as e:
            print("   [wake word unavailable, listening to everything instead]", str(e)[:150])
            log_action("WAKEWORD_ERROR", e)
    if mode == "push_to_talk" and "ptt" not in _listen_started:
        try:
            ptt_key()
        except ValueError as e:
            print("   [push-to-talk]", e)
        _listen_started.add("ptt")
        threading.Thread(target=_ptt_loop, daemon=True, name="push to talk").start()
        print(f"   [push-to-talk: hold {config.get('audio.push_to_talk_key', 'F8')} while you speak]")
    return mode
