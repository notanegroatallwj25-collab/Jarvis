"""JARVIS entry point.
   python jarvis.py           terminal mode (talk to him)
   python jarvis.py --gui     window mode
   python jarvis.py --setup   the setup window again (name, AI keys, microphone, parts)
   python jarvis.py --text    keyboard only: type requests in the terminal, no microphone (good for testing)"""
import datetime, os, queue, re, subprocess, sys, threading, time


def _right_python():
    """Jarvis needs his own packages (Whisper, the neural voice, the tray icon...). Started with another
    Python (e.g. VS Code picked the old .venv), he restarts himself with the right one."""
    try:
        import faster_whisper, edge_tts, pystray  # noqa: F401
        return
    except ImportError as e:
        missing = e.name
    env_py = next((p for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "env", "Scripts", "python.exe"),      # Install Jarvis.bat
                               os.path.join(os.path.expanduser("~"), "jarvis-env", "Scripts", "python.exe")) if os.path.isfile(p)), "")
    if env_py and os.path.normcase(os.path.abspath(sys.executable)) != os.path.normcase(env_py) \
            and not os.environ.get("JARVIS_RELAUNCHED"):
        print(f"This Python ({sys.executable}) is missing '{missing}'. Restarting with the right one...")
        env = dict(os.environ, JARVIS_RELAUNCHED="1")
        sys.exit(subprocess.call([env_py, os.path.abspath(__file__)] + sys.argv[1:], env=env))
    print(f"WARNING: '{missing}' is not installed in {sys.executable}. Hearing and voice will be worse. "
          f"Run 'Install Jarvis.bat' once, then start Jarvis with start_jarvis.bat.")


_right_python()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import displays  # noqa: E402,F401  (first: then Windows gives real pixels for every screen, also with different scaling)
if {"--encrypt-keys", "--decrypt-keys", "--key-status"} & set(sys.argv):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from core import vault as _v
    st = _v.status()
    if "--encrypt-keys" in sys.argv:
        r = _v.migrate()
        print(f"Encrypted {len(r['moved'])} key(s): {', '.join(r['moved']) or 'none (already done)'}")
        if r["backup"]:
            print(f"An encrypted copy of the old .env is kept in {r['backup']}")
    elif "--decrypt-keys" in sys.argv:
        names = _v.unmigrate()
        print(f"Put {len(names)} key(s) back into .env as plain text; the vault is removed.")
    st = _v.status()
    if st.get("broken"):
        print(f"The encrypted keys cannot be opened ({st['broken']}). They only open for the Windows account that saved them. Put the keys in again, or restore a backup.")
    print(f"Encrypted (data\\vault.dpapi): {', '.join(st['encrypted']) or 'none'}")
    print(f"Plain text in .env:          {', '.join(st['plain']) or 'none'}")
    sys.exit(0)
if "--check" in sys.argv:
    print("Python:", sys.executable)
    for mod, what in (("faster_whisper", "hearing (Whisper)"), ("edge_tts", "neural voice"), ("pystray", "tray icon"),
                      ("playwright", "automation browser"), ("winrt.windows.media.ocr", "screen text reading")):
        try:
            __import__(mod); print(f"  OK       {what}")
        except ImportError:
            print(f"  MISSING  {what} ({mod})")
    print("Brains:")
    from core import config as _c, llm as _l
    print(f"  {'OK      ' if os.environ.get('GEMINI_API_KEY') else 'MISSING '} gemini key")
    for _n, _p in (_c.get("models.providers", {}) or {}).items():
        _k = len(_l.keys(_p)) if isinstance(_p, dict) and _p.get("key_env") else 0
        if _k > 1:
            print(f"  OK       {_n}: {_k} accounts (when one is out, the next one answers)")
    _l.discover(verbose=True)
    for _t in _l.TIERS:
        print(f"  {_t}: " + " > ".join(_l.tier_models(_t)))
    sys.exit(0)
import requests

try:
    sys.stdout.reconfigure(errors="replace", line_buffering=True)
except Exception:
    pass


from core import vault as _vault          # (redaction: knows the key values once config has loaded them)


class _Tee:
    """Everything printed also goes to logs\\console-<date>.log, so a session can be read back later
    (what he heard, what he said, which brain answered and how long each step took)."""
    def __init__(self, stream, path, header=True):
        self.stream, self.file = stream, open(path, "a", encoding="utf-8", buffering=1)
        if header:
            self.file.write(f"\n===== session started {datetime.datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
        self.at_line_start = True

    def write(self, s):
        s = _vault.redact(s)                  # a key value never reaches the screen or the log
        try:
            _console_q.put_nowait((self.stream, s))  # the console is written by a helper thread: never blocks Jarvis
        except queue.Full:
            pass
        out = []
        for part in s.splitlines(keepends=True):
            if self.at_line_start and part.strip():
                out.append(datetime.datetime.now().strftime("%H:%M:%S ") + part)
            else:
                out.append(part)
            self.at_line_start = part.endswith("\n")
        self.file.write("".join(out))
        return len(s)

    def flush(self):
        try:
            self.file.flush()                        # the console is flushed by its writer thread
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self.stream, name)


_console_q = queue.Queue(maxsize=5000)


def _console_writer():
    """A click inside the PowerShell window puts it in 'select' mode, and then every print waits until the
    selection ends. That froze his hearing (a 'yes' handled 10 s to a minute late). Printing to the console
    now happens here, so only this thread can wait."""
    while True:
        stream, s = _console_q.get()
        try:
            stream.write(s)
            if s.endswith("\n"):
                stream.flush()
        except Exception:
            pass


def _no_quick_edit():
    """Turn off the console's click-to-select mode for this window (it pauses all output)."""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, (mode.value & ~0x0040) | 0x0080)     # no QUICK_EDIT, keep EXTENDED_FLAGS
    except Exception:
        pass


def _drain_console():
    end = time.time() + 1.5
    while not _console_q.empty() and time.time() < end:
        time.sleep(0.05)


def _only_one():
    """A second Jarvis would hear, answer and open everything twice. Returns False when one is already running."""
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _only_one.handle = kernel.CreateMutexW(None, False, "Local\\JarvisAssistantRunning")     # kept until he closes
    return ctypes.get_last_error() != 183                                                     # 183 = it exists


if __name__ == "__main__" and "--text" not in sys.argv and not _only_one():
    print("Jarvis is already running (look for the orb or the tray icon). This second start was stopped.")
    sys.exit(0)

if __name__ == "__main__":                 # only when Jarvis really runs (tests import this file: no log copy)
    import atexit
    atexit.register(_drain_console)
    threading.Thread(target=_console_writer, daemon=True).start()
    _no_quick_edit()
    _logdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
    os.makedirs(_logdir, exist_ok=True)
    sys.stdout = _Tee(sys.stdout, os.path.join(_logdir, f"console-{datetime.date.today()}.log"))
    sys.stderr = _Tee(sys.stderr, os.path.join(_logdir, f"console-{datetime.date.today()}.log"), header=False)   # crashes too
    print(f"Python: {sys.executable}")

from core import config, events, memory, voice, brain, llm, tasks
from core import tool_registry as registry
from core.logger import log_action

NAME = config.user()
TEXT_MODE = "--text" in sys.argv
ANSWER = re.compile(r"(?i)^(yes|yeah|yep|sure|ok|okay|please|no|nope|not now|no thanks|نعم|اه|أيوه|ايوه|اكيد|أكيد|"
                    r"تمام|لا|لأ|مش هلأ|لا شكرا)( please| sir| jarvis| thanks)*\W*$")
FILLER = {"the", "huh", "a", "uh", "um", "hmm", "and", "oh", "yeah", "okay", "so", "well"}
# a sentence ending like this was probably cut off by a pause ("Can you play the...")
DANGLING = re.compile(r"(?i)(\.\.\.|…|\b(the|a|an|to|for|of|with|and|or|but|me|my|your|his|her|this|that|some|play|open|"
                      r"show|find|search|put|can you|could you|please|about|from|in|on|at|is|are|like|want|need)[\s,]*$|"
                      r"(^|\s)(ال|على|في|من|عن|مع|الى|إلى|لي|افتح|شغل|شغلي|بدي|ممكن|يا)\s*$)")
YES_NO_ONLY = re.compile(r"(?i)^\W*(yes|yeah|yep|no|nope|ok|okay|sure|نعم|ايوه|أيوه|اه|لا|تمام|موافق)( (yes|no|please|sir|نعم|لا))*\W*$")


def mode():
    return config.get("conversation.mode", "open")


def mood_command(cmd, lang=None):
    """'Night mood', 'turn off coding mode', 'وضع الدراسة': done at once, without a brain. True when it was one."""
    from core import moods
    if not moods.understand(cmd):
        return False
    lang = "ar" if voice.has_arabic(cmd) else "en"
    voice.new_task()                                 # 'stop' works while things open
    log_action("REQUEST", cmd)
    events.emit("heard", text=cmd)
    events.emit("state", value="thinking")
    try:
        said = moods.command(cmd, lang)
    except Exception as e:
        log_action("MOOD_ERROR", e)
        said = "Sorry sir, the mood did not change: something went wrong. It is in the log."
    finally:
        voice.task_finished()
    if said:
        voice.say(said, lang=lang)
        brain.history.extend([{"role": "user", "content": cmd}, {"role": "assistant", "content": said}])
        del brain.history[:-24]
    events.emit("task_done", stopped=False)
    events.emit("state", value="listening")
    return bool(said)


def quick_command(cmd, strict=False):
    """Commands handled instantly without the AI brain. Returns True (handled), False, or 'quit'.
    strict: heard without his name, outside a conversation (a TV must not switch the mood)."""
    low = voice.normalize(cmd)
    if not strict and mood_command(cmd):
        return True
    if re.search(r"\b(use local|go local|offline mode|local brain)\b", low):
        voice.say("The local brain was removed, sir. I only use the online brains now."); return True
    if re.search(r"\b(online mode|use gemini|go online)\b", low):
        brain.mode = "auto"; voice.say("Back online, sir."); return True
    if re.fullmatch(r"(goodbye|shut down|shutdown|turn off|exit|quit)( jarvis)?", low):
        voice.say("Goodbye sir."); log_action("EXIT", "user said goodbye")
        from core import moods
        moods.goodbye()                              # the screen gets its own brightness back
        return "quit"
    if re.fullmatch(r"(what's the |what is the )?(status|job status|jobs|background jobs)( please)?", low):
        from core import jobs
        voice.say(jobs.spoken_summary()); return True
    if re.fullmatch(r"(resume|continue)( the)?( last| unfinished| interrupted)?( task)?( please)?", low) and tasks.interrupted_task():
        brain.resume_interrupted(); return True
    if re.fullmatch(r"(jarvis )?(what time is it|what's the time|what is the time|time please|the time)( now)?( please)?( jarvis)?",
                    low) or re.fullmatch(r"(كم الساعة|كم الساعه|قديش الساعة|قديش الساعه|الساعة كم|الساعه كم|ايش الساعة|شو الساعة)( الآن| هلأ| هلق| هسا| يا جارفس)?", cmd.strip(" ?؟.!")):
        now = datetime.datetime.now()
        if voice.has_arabic(cmd):
            voice.say(f"الساعة الآن {now:%I:%M}.", lang="ar")
        else:
            voice.say(f"It's {now.strftime('%I:%M %p').lstrip('0')}, sir.")
        return True
    if re.fullmatch(r"(which|what) (brain|model) are you (using|on)", low):
        voice.say(f"I last used {brain.last_model or 'nothing yet'}. Mode is {brain.mode}."); return True
    return False


def start_ollama():
    """Make sure Ollama runs, for a local brain in models.tiers.local. Runs in the background."""
    url = config.get("models.ollama_url", "http://localhost:11434")
    try:
        requests.get(url, timeout=2); return
    except Exception:
        pass
    try:
        subprocess.Popen(["ollama", "serve"], creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception as e:
        print("   [Ollama is not running: memory search uses plain word matching]", e)


def is_for_me(text, woke, in_conversation, conf, during_speech=False):
    """Decide whether a heard sentence is a request. Returns (yes, strict). strict = the brain may answer IGNORE."""
    if woke:
        return True, False
    if voice.name_only():
        return False, False                 # no "Hey Jarvis": not for him, whatever was said
    n = voice.normalize(text)
    min_conf = float(config.get("conversation.min_confidence", 0.45))
    if during_speech and conf < float(config.get("conversation.min_confidence_while_speaking", 0.6)):
        print(f"   [ignored: unclear sound while I was talking, confidence {conf:.2f}] {__import__('core.privacy', fromlist=['x']).spoken(text)}")
        return False, False                 # his own voice or room noise, not a request
    if in_conversation:
        return (n not in FILLER and conf >= min_conf * 0.8), False
    if mode() != "open":
        return False, False
    ok = len(n.split()) >= int(config.get("conversation.min_words", 3)) and conf >= min_conf
    return ok, True                         # outside a conversation: let the brain ignore background talk


def startup_extras():
    """Plugins, MCP servers, scheduler and the background monitor. Failures here never stop Jarvis."""
    for label, fn in (("moods", lambda: __import__("core.moods", fromlist=["x"]).restore()),
                      ("plugins", lambda: __import__("core.plugins", fromlist=["x"]).load_all()),
                      ("MCP servers", lambda: __import__("core.mcp_client", fromlist=["x"]).start_all()),
                      ("scheduler", lambda: __import__("core.jobs", fromlist=["x"]).start_scheduler()),
                      ("monitor", lambda: __import__("tools.system", fromlist=["x"]).start_monitor()),
                      ("phone remote", lambda: __import__("core.phone", fromlist=["x"]).start()),
                      ("prayer times", lambda: config.feature("prayer") and __import__("core.prayer", fromlist=["x"]).start()),
                      ("football", lambda: config.feature("football") and __import__("core.football", fromlist=["x"]).start()),
                      ("monitor", lambda: __import__("core.watcher", fromlist=["x"]).start()),
                      ("backups and daily check", lambda: __import__("core.backup", fromlist=["x"]).start()),
                      ("microphone privacy", lambda: __import__("core.privacy", fromlist=["x"]).start()),
                      ("file index", lambda: threading.Thread(target=__import__("core.organizer", fromlist=["x"]).warm_index,
                                                              daemon=True, name="file-index").start())):
        try:
            fn()
        except ModuleNotFoundError as e:
            print(f"   [{label} not available: {e}]")
        except Exception as e:
            print(f"   [{label} failed to start: {e}]")
            log_action("START_ERROR", f"{label}: {e}")


def _text_input_thread():
    while True:
        try:
            line = input()
        except EOFError:
            events.typed.put("goodbye"); return
        if line.strip():
            events.typed.put(line.strip())


_microphone = None                       # keeps the microphone open


def open_microphone(say=False):
    """Start listening. Without a microphone or recognizer he goes on with typing."""
    global _microphone
    try:
        _microphone = voice.start()
        if say:
            events.notify("system", "I can hear you now, sir." + (" Say Hey Jarvis first." if voice.name_only() else ""), "Jarvis")
    except voice.NoMicrophone as e:
        print(f"   [no microphone: {e}]")
        log_action("NO_MICROPHONE", e)
        if config.get("audio.microphone", True):      # switched off on purpose: nothing to report
            events.notify("system", f"I cannot hear you, sir: {e}. You can type to me.", "Jarvis")


def run_assistant():
    """The whole assistant. Runs in the main thread (terminal) or a worker thread (GUI)."""
    t_start = time.time()
    print("Loading Jarvis...")
    config._watch()
    from core import llm as _llm
    threading.Thread(target=_llm.discover, daemon=True).start()   # today's free backup models
    events.emit("state", value="starting")
    if llm.tier_models("local"):                  # only if a local brain is configured (it was removed)
        threading.Thread(target=start_ollama, daemon=True).start()
    memory.init()
    registry.load_tools()
    startup_extras()
    brain.init()
    print("Online brain key found." if llm.has_key("fast") else "WARNING: no AI key yet: only simple commands work. Add one in Settings.")
    if TEXT_MODE:
        print("Text mode: type a request and press Enter. Type 'goodbye' to quit.")
        voice.start_speaker_only()
        threading.Thread(target=_text_input_thread, daemon=True).start()
    else:
        if voice.needs_download():        # the first start: he can type meanwhile
            print("Downloading the speech recognizer in the background...")
            events.notify("system", "I am downloading my hearing, sir. It takes some minutes, only this once. You can already type to me.", "Jarvis")
            threading.Thread(target=open_microphone, args=(True,), daemon=True, name="first microphone start").start()
        else:
            print("Stay quiet for one second (measuring room noise)...")
            open_microphone()
    log_action("START", f"{len(registry.TOOLS)} tools loaded, mode={mode()}, {time.time() - t_start:.0f}s")
    events.emit("ready")
    hour = datetime.datetime.now().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    voice.say(f"{greeting} {NAME}. Jarvis is online.")
    if not llm.has_key("fast") and not llm.has_key("smart"):
        voice.say("I have no AI key yet, sir, so I can only do simple things. Open Settings and add a free Gemini key: it takes one minute.")
    from core import clips
    clips.warm_all()                              # short phrases and chess moves, ready to play without a download
    unfinished = tasks.interrupted_task()
    if unfinished:
        voice.say(f"Sir, I was in the middle of a task when I was interrupted: {unfinished['request'][:120]}. "
                  f"Say {'Hey Jarvis, ' if voice.name_only() else ''}resume to continue it, or ignore this and I will drop it.")
    talk_until = time.time() + float(config.get("conversation.window_seconds", 45))
    sleeping = False
    question_until = 0
    while True:
        if not voice.user_speaking():
            try:
                notice = events.alerts.get_nowait()
                voice.say(notice)
                # what he said on his own is part of the conversation: "clear it" right after "drive C is almost
                # full" must mean drive C (before, only notices ending in a question were remembered)
                brain.history.append({"role": "assistant", "content": notice[:400]})
                del brain.history[:-24]
                if notice.rstrip().endswith("?"):        # he asked something ("would you like to watch?"):
                    talk_until = time.time() + float(config.get("conversation.window_seconds", 45))
                    voice.conversation_until = talk_until  # a plain "yes" / "no" now counts
                    question_until = time.time() + 60
                    voice.yes_until = time.time() + 30
            except queue.Empty:
                pass
        if time.time() > talk_until:
            from core import permissions
            permissions.end_conversation("the conversation window closed")
        try:
            typed = events.typed.get_nowait().strip()
        except queue.Empty:
            typed = ""
        lang, conf, strict, source, alt = None, 1.0, False, "typed", ""
        if typed:                                    # typed text is always meant for him
            text, sleeping = typed, False
            cmd, _ = voice.strip_wake(typed)
            lang = "ar" if voice.has_arabic(typed) else "en"
            if events.gui_active:
                print(f"YOU (typed): {__import__('core.privacy', fromlist=['x']).spoken(text)}")
        else:
            h = voice.next_heard(0.2)
            if not h:
                continue
            text, lang, conf, source, alt = h.text, h.lang, h.conf, "voice", h.alt
            during = h.during_speech
            waited = time.time()
            if DANGLING.search(text.strip()) and voice.name_only():
                voice.listen_more(3)                  # the rest of this sentence comes without his name
            while DANGLING.search(text.strip()) and time.time() - waited < 2.5:
                more = voice.next_heard(0.3)          # you paused in the middle of the sentence: wait for the rest
                if more:
                    text = text.rstrip(" .…") + " " + more.text
                    conf = min(conf, more.conf)
                    print(f"   [joined with the rest of your sentence] {__import__('core.privacy', fromlist=['x']).spoken(text)}")
                    waited = time.time()
                elif voice.user_speaking():
                    waited = max(waited, time.time() - 1.0)
            from core import permissions
            if YES_NO_ONLY.match(text) and time.time() - permissions.last_answer_at < 8:
                print(f"   [ignored a late '{__import__('core.privacy', fromlist=['x']).spoken(text)}': the question was already answered]")
                continue
            cmd, woke = voice.strip_wake(text)
            woke = woke or h.woke                     # push-to-talk: held the key, so it is for him
            if sleeping and not woke:
                continue
            if woke:
                sleeping = False
            if time.time() < question_until and ANSWER.match(voice.normalize(text)):
                woke = True                           # "yeah" / "okay" / "no" answers the question he just asked
            yes, strict = is_for_me(text, woke, time.time() < talk_until, conf, during)
            if not yes:
                continue
            from core import privacy
            print(f"YOU: {privacy.spoken(text)}   (confidence {conf:.2f}, {lang})")
        if re.search(r"\b(go to sleep|that's all|stop listening|mute yourself)\b", voice.normalize(cmd)):
            events.emit("heard", text=text)
            voice.say("Standing by. Say my name when you need me.")
            sleeping, talk_until = True, 0
            voice.conversation_until = 0
            from core import permissions
            permissions.end_conversation("standby")
            continue
        if unfinished and re.fullmatch(r"(no|nope|ignore( it| this| that)?|drop it|forget it|leave it|never mind|"
                                       r"skip it|لا|خلص|انسى|اتركها|انساها)( please| sir| jarvis)*", voice.normalize(cmd)):
            tasks.discard_interrupted(); unfinished = None
            voice.say("Dropped it, sir." if not voice.has_arabic(cmd) else "تمام، تركتها.")
            continue
        if unfinished and not re.search(r"\b(resume|continue)\b", voice.normalize(cmd)):
            tasks.discard_interrupted(); unfinished = None
        if not cmd:
            voice.say("Yes sir?")
            if voice.name_only():
                voice.listen_more(9)                  # what he says now is the request
        else:
            handled = quick_command(cmd, strict)
            if handled == "quit":
                return
            if not handled:
                reply = brain.think(cmd, lang=lang, confidence=conf, source=source, strict=strict, alt=alt)
                if str(reply or "").rstrip().endswith(("?", "؟")):
                    voice.yes_until = time.time() + 30    # he asked: a plain yes / no is enough
                if strict and not reply:
                    continue                          # ignored background talk does not open a conversation
            unfinished = None
        talk_until = time.time() + float(config.get("conversation.window_seconds", 45))
        voice.conversation_until = talk_until


if __name__ == "__main__":
    if "--text" not in sys.argv and "--no-setup" not in sys.argv:
        from ui import setup_window
        if "--setup" in sys.argv or setup_window.needed():
            if not setup_window.run():                    # closed before the end: ask again next time
                print("Setup was closed. Start Jarvis again to continue it.")
                os._exit(0)
            NAME = brain.NAME = config.user()
    if "--gui" in sys.argv or "--setup" in sys.argv:
        from ui.app import launch
        launch(run_assistant)
    else:
        try:
            run_assistant()
        except KeyboardInterrupt:
            pass
        os._exit(0)
