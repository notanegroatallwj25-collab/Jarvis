"""The Settings page: sections that scroll, a search box, and every change saved the moment it is made (no Save button).
Keys (microphone on/off, push-to-talk) are set by pressing them: click the button, press the key."""
import ctypes, datetime, time
import customtkinter as ctk
from core import config, privacy, voice
from ui import theme
from ui.theme import c
P = theme.P
BG, PANEL2, LINE, CARD = P["BG"], P["PANEL2"], P["LINE"], P["CARD"]
ACCENT, ACCENT2, TEXT, DIM = P["ACCENT"], P["ACCENT2"], P["TEXT"], P["DIM"]
GOOD, WARN, BAD = P["GOOD"], P["WARN"], P["BAD"]
FONT = theme.FONT

# (section, [(setting, label, kind)])   kind: list = choices, "bool" = switch, "key" = press a key, None = text, "smart"
SECTIONS = [
    ("You", [
        ("user_name", "Your name (after restart)", None),
        ("style.address", "He calls you", ["sir", "ma'am", "name"]),
        ("permissions.ask", "He asks before using mouse, keyboard and files", ["all", "important"])]),
    ("Microphone and keys", [
        ("audio.listen_mode", "Microphone", ["always", "wake_word", "push_to_talk"]),
        ("audio.push_to_talk_key", "Push-to-talk key (hold while you speak)", "key"),
        ("audio.mic_hotkey", "Microphone on/off key (works in any app)", "key"),
        ("conversation.mode", "Name needed", ["open", "wake"]),
        ("conversation.barge_in", "Interrupt him by", ["voice", "words"]),
        ("conversation.window_seconds", "Conversation window (seconds)", None),
        ("audio.wake_sound", "Beep on 'Hey Jarvis'", "bool"),
        ("audio.personal_wake_word", "Only my voice: ignore other people (train your voice first)", "bool"),
        ("audio.end_silence", "Silence that ends a sentence (seconds)", None),
        ("audio.hint_words", "Names he should recognize", None),
        ("audio.whisper_device", "Speech recognition on (after restart)", ["auto", "cuda", "cpu"])]),
    ("His voice and style", [
        ("style.personality", "Personality", ["classic", "formal", "friendly", "calm"]),
        ("style.reply_length", "Answer length", ["short", "normal", "detailed"]),
        ("audio.tts_volume", "Speech volume (%)", None),
        ("audio.tts_rate", "Speech speed (e.g. +5% or -10%)", None),
        ("audio.tts_engine", "Voice (after restart)", ["edge", "sapi"]),
        ("audio.tts_voice_en", "English voice", None),
        ("audio.tts_voice_ar", "Arabic voice", None)]),
    ("Brains", [
        ("router.smart_until", "Very smart mode (strongest brains for real questions)", "smart"),
        ("router.default_tier", "Brain for normal requests (smart = even quick commands)", ["fast", "smart"]),
        ("models.hedge_after_seconds", "Quick brain silent: ask a 2nd one after (seconds)", None),
        ("models.hedge_smart_seconds", "Strong brain silent: ask a 2nd one after (seconds)", None),
        ("agent.max_failures", "Failed attempts before he asks you", None),
        ("memory.auto_learn", "Learn facts about you automatically", "bool")]),
    ("What he says aloud", [
        ("notifications.speak_reminders", "Reminders", "bool"),
        ("notifications.speak_jobs", "Finished jobs", "bool"),
        ("notifications.speak_system", "System warnings", "bool"),
        ("notifications.speak_minecraft", "Minecraft news", "bool"),
        ("notifications.speak_briefing", "The morning briefing", "bool"),
        ("notifications.quiet_hours", "Quiet hours (e.g. 23:00-07:00)", None)]),
    ("Morning briefing", [
        ("briefing.enabled", "Morning briefing", "bool"),
        ("briefing.time", "Time (HH:MM)", None),
        ("briefing.days", "Days (every day, weekdays, ...)", None),
        ("secretary.city", "City for the weather", None)]),
    ("Prayer", [
        ("prayer.notify_15", "Reminder 15 minutes before", "bool"),
        ("prayer.notify_10", "Reminder 10 minutes before", "bool"),
        ("prayer.notify_prayers", "Prayers with reminders", None),
        ("prayer.spoken", "Speak the reminders", "bool"),
        ("prayer.sound", "Chime before reminders", "bool"),
        ("prayer.time_format", "Time format", ["24", "12"]),
        ("prayer.method", "Calculation method", ["jordan", "egypt", "mwl", "makkah", "karachi", "isna"]),
        ("prayer.asr", "Asr method", ["standard", "hanafi"])]),
    ("Parts of Jarvis (after restart)", [
        ("features.life", "My life: habits, goals, money, gym", "bool"),
        ("features.chess", "Chess", "bool"),
        ("features.prayer", "Prayer times", "bool"),
        ("features.football", "Football", "bool"),
        ("features.minecraft", "Minecraft player", "bool"),
        ("audio.microphone", "Microphone (off = you type)", "bool")]),
    ("Look (after restart)", [
        ("ui.style", "Style", ["mylifeos", "classic"]),
        ("ui.theme", "Theme", ["dark", "light"]),
        ("ui.language", "Window language", ["en", "ar"])]),
    ("Privacy", [
        ("privacy.mute_when_locked", "Microphone off while the PC is locked", "bool"),
        ("privacy.log_speech", "Write what I say into the log files", "bool")]),
]
SMART = ["Off", "Until tomorrow night", "For a week", "Always"]
NUMBERS = {k for _, rows in SECTIONS for k, label, _ in rows if "(seconds)" in label or "(%)" in label} | {"agent.max_failures"}
TYPING = set("abcdefghijklmnopqrstuvwxyz0123456789`") | {"space", "backquote"}     # keys needed for typing


def smart_choice(now=None):
    """The very smart menu's entry for the saved end time."""
    until = str(config.get("router.smart_until", "") or "")
    now = now or datetime.datetime.now()
    try:
        left = datetime.datetime.fromisoformat(until) - now
    except ValueError:
        return SMART[0]
    if left.total_seconds() <= 0:
        return SMART[0]
    return SMART[3] if left.days > 60 else SMART[2] if left.days >= 2 else SMART[1]


def smart_value(choice, now=None):
    now = now or datetime.datetime.now()
    if choice == SMART[3]:
        return "2099-01-01 00:00"
    if choice in SMART[1:3]:
        return (now + datetime.timedelta(days=1 if choice == SMART[1] else 7)).strftime("%Y-%m-%d") + " 23:59"
    return ""


def parse(key, text):
    """What he typed -> the value to save. ValueError with a sentence he can read when it cannot be right."""
    text = str(text).strip()
    if key in NUMBERS:
        try:
            n = float(text.replace("%", ""))
        except ValueError:
            raise ValueError(f"'{text}' is not a number") from None
        if n < 0:
            raise ValueError("it cannot be below 0")
        return int(n) if n == int(n) else n
    if key == "briefing.time":
        try:
            return datetime.datetime.strptime(text, "%H:%M").strftime("%H:%M")
        except ValueError:
            raise ValueError("write the time like 08:00") from None
    if key == "notifications.quiet_hours":
        if text.lower() in ("", "off", "none"):
            return ""
        try:
            a, b = (datetime.datetime.strptime(x.strip(), "%H:%M").strftime("%H:%M") for x in text.split("-"))
        except ValueError:
            raise ValueError("write a start and an end, like 23:00-07:00, or leave it empty") from None
        return f"{a}-{b}"
    if key == "prayer.time_format":
        return int(text)
    return text


def key_problem(key, name):
    """Why this key cannot be used for this setting ('' = fine)."""
    if name in TYPING:
        return "That key is needed for typing. Pick F1-F24, Pause, Scroll Lock, right Ctrl or a side mouse button."
    other = "audio.mic_hotkey" if key == "audio.push_to_talk_key" else "audio.push_to_talk_key"
    if name and name == str(config.get(other, "") or "").lower():
        return "That key is already used for the other microphone setting."
    return ""


def pretty(name):
    return {"": "none", "capslock": "Caps Lock", "scrolllock": "Scroll Lock", "rightctrl": "Right Ctrl",
            "rightalt": "Right Alt", "rightshift": "Right Shift", "mouse4": "Mouse 4 (side)",
            "mouse5": "Mouse 5 (side)", "pageup": "Page Up", "pagedown": "Page Down"}.get(name, str(name).capitalize())


class SettingsPage:
    def __init__(self, app, tab):
        self.app, self.rows, self.cards, self.widgets = app, [], [], {}
        self._capture = None
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 8))
        top.grid_columnconfigure(1, weight=1)
        self.search = ctk.CTkEntry(top, placeholder_text="Search settings...", width=250, height=36, corner_radius=12,
                                   fg_color=PANEL2, border_color=LINE, text_color=TEXT)
        self.search.grid(row=0, column=0, sticky="w")
        self.search.bind("<KeyRelease>", lambda e: self.filter(self.search.get()))
        self.note = ctk.CTkLabel(top, text="Every change is saved at once.", text_color=DIM, anchor="w", justify="left",
                                 wraplength=480)
        self.note.grid(row=0, column=1, sticky="ew", padx=14)
        self.body = ctk.CTkScrollableFrame(tab, fg_color="transparent", scrollbar_button_color=LINE,
                                           scrollbar_button_hover_color=c("#33405a"))
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.grid_columnconfigure(0, weight=1)
        self._keys_section()
        for title, rows in SECTIONS:
            if title != "Prayer" or config.feature("prayer"):
                self._section(title, rows)
        self._start_section()
        self._voice_section()
        self.empty = ctk.CTkLabel(self.body, text="No setting matches that.", text_color=DIM)
        self.filter("")

    # ------------------------------------------------------------ building
    def _card(self, title):
        card = ctk.CTkFrame(self.body, fg_color=BG, corner_radius=14, border_width=1, border_color=LINE)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=title, text_color=ACCENT, font=ctk.CTkFont(FONT, 13, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(10, 4))
        self.cards.append(card)
        return card

    def _section(self, title, rows):
        card = self._card(title)
        for i, (key, label, kind) in enumerate(rows, 1):
            lab = ctk.CTkLabel(card, text=label, text_color=TEXT, anchor="w", font=ctk.CTkFont(FONT, 13))
            w = self._widget(card, key, kind)
            self.widgets[key] = (w, kind)
            lab.grid(row=i, column=0, sticky="w", padx=16, pady=6)
            w.grid(row=i, column=1, sticky="e", padx=16, pady=6)
            self.rows.append((card, i, lab, w, f"{title} {label} {key}".lower()))
        self.load()

    def _widget(self, card, key, kind):
        if kind == "bool":
            w = ctk.CTkSwitch(card, text="", width=46, progress_color=GOOD, button_color=TEXT)
            w.configure(command=lambda: self.save(key, bool(w.get())))
            return w
        if kind == "key":
            return ctk.CTkButton(card, text="", width=230, height=32, corner_radius=10, fg_color=PANEL2, text_color=TEXT,
                                 hover_color=LINE, border_width=1, border_color=LINE, command=lambda: self.capture(key))
        if kind is None:
            w = ctk.CTkEntry(card, width=230, fg_color=PANEL2, border_color=LINE, text_color=TEXT)
            w.bind("<Return>", lambda e: self.save(key, w.get()))
            w.bind("<FocusOut>", lambda e: self.save(key, w.get()))
            return w
        return ctk.CTkOptionMenu(card, width=230, values=SMART if kind == "smart" else kind, fg_color=PANEL2,
                                 button_color=PANEL2, button_hover_color=LINE, text_color=TEXT, command=lambda v: self.save(key, v))

    def _keys_section(self):
        from ui.keys_panel import KeysPanel
        card = self._card("AI services and keys")
        panel = KeysPanel(card, first=2)
        panel.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 10))
        self.rows.append((card, 1, panel, None, "ai services and keys api key brain gemini groq openrouter nvidia openai claude anthropic cloudflare"))

    def _start_section(self):
        from core import shortcuts
        card = self._card("Starting Jarvis")
        for i, (where, text) in enumerate((("Startup", "Start together with Windows"), ("Desktop", "Shortcut on the desktop"),
                                           ("Programs", "Shortcut in the Start menu")), 1):
            lab = ctk.CTkLabel(card, text=text, text_color=TEXT, anchor="w", font=ctk.CTkFont(FONT, 13))
            w = ctk.CTkSwitch(card, text="", width=46, progress_color=GOOD, button_color=TEXT)
            try:
                w.select() if shortcuts.exists(where) else w.deselect()
            except Exception:
                pass

            def flip(w=w, where=where, text=text):
                try:
                    shortcuts.set_on(where, bool(w.get()))
                    self.tell(f"✓  {text}: {'on' if w.get() else 'off'}.")
                except Exception as e:
                    self.tell(f"{text}: that did not work, {e}.", BAD)
            w.configure(command=flip)
            lab.grid(row=i, column=0, sticky="w", padx=16, pady=6)
            w.grid(row=i, column=1, sticky="e", padx=16, pady=6)
            self.rows.append((card, i, lab, w, f"starting jarvis {text} autostart shortcut".lower()))

    def _voice_section(self):
        card = self._card("Train his wake word with your voice")
        box = ctk.CTkFrame(card, fg_color="transparent")
        box.grid(row=1, column=0, sticky="w", padx=12, pady=(0, 12))
        from ui import pages
        ctk.CTkButton(box, text="🎙  Train my wake word...", fg_color=PANEL2, text_color=TEXT, hover_color=LINE,
                      command=lambda: pages.WakeTrainer(self.app)).pack(side="left", padx=4)
        ctk.CTkButton(box, text="Delete my voice recordings", fg_color=PANEL2, text_color=TEXT,
                      hover_color=c("#3a1d24"), command=self.app._delete_voice).pack(side="left", padx=4)
        self.app.voice_note = ctk.CTkLabel(box, text=self.app._voice_status(), text_color=DIM)
        self.app.voice_note.pack(side="left", padx=8)
        self.rows.append((card, 1, box, None, "wake word train voice recordings delete"))

    # ------------------------------------------------------------ values
    def load(self):
        """Show the saved values (they can also change by voice, or in config.yaml)."""
        focus = self.app.focus_get()
        for key, (w, kind) in self.widgets.items():
            v = config.get(key, "")
            if kind == "bool":
                w.select() if v is True or str(v).lower() == "true" else w.deselect()
            elif kind == "key":
                if self._capture is None or self._capture["key"] != key:
                    w.configure(text=pretty(str(v or "").lower()) + "   ·   change", text_color=TEXT, border_color=LINE)
            elif kind == "smart":
                w.set(smart_choice())
            elif kind is None:
                if focus is not getattr(w, "_entry", w) and w.get() != str(v if v is not None else ""):
                    w.delete(0, "end"); w.insert(0, str(v if v is not None else ""))
            else:
                w.set(str(v) if str(v) in kind else kind[0])

    def tell(self, text, color=GOOD):
        self.note.configure(text=text, text_color=color)

    def label(self, key):
        return next(lab for _, rows in SECTIONS for k, lab, _ in rows if k == key).split(" (")[0]

    def save(self, key, value):
        kind = self.widgets[key][1]
        try:
            value = smart_value(value) if kind == "smart" else value if kind in ("bool", "key") else parse(key, value)
            old = config.get(key, "")
            if value == (old if old is not None else "") and type(value) is not bool or value is old:
                return True
            if key == "audio.personal_wake_word" and value:
                from core import voiceprint
                if not voiceprint.trusted():
                    self.load()
                    self.tell("Train your wake word first: the button is at the bottom of this page.", WARN)
                    return False
            config.save_values({key: value})                # only this line changes; comments stay
            extra = self._apply(key, value)
        except Exception as e:
            self.tell(f"{self.label(key)}: not saved, {e}.", BAD)
            self.load()
            return False
        self.load()
        self.tell(f"✓  {self.label(key)} saved." + (f" {extra}" if extra else ""), WARN if extra else GOOD)
        return True

    def _apply(self, key, value):
        """What must happen besides saving. Returns a remark for him, or ''."""
        if key in config.OVERLAY:
            from core import moods
            return f"Only for {moods.active().name} mood: your normal setting comes back when you leave it."
        if key == "audio.personal_wake_word":
            from core import wakeword
            wakeword.unload()
        if key == "audio.listen_mode":
            voice.start_listen_mode()
            if value == "push_to_talk":
                return f"Hold {pretty(str(config.get('audio.push_to_talk_key', 'f8')))} while you speak."
        if key == "audio.push_to_talk_key" and voice.listen_mode() != "push_to_talk":
            return "It works only when Microphone (first row) is set to push_to_talk."
        if key == "router.default_tier" and hasattr(self.app, "brain_seg"):
            self.app.brain_seg.set("Smart" if value == "smart" else "Auto")
        return ""

    # ------------------------------------------------------------ pressing a key
    def _down(self):
        """Names of the keys held down now."""
        get = ctypes.windll.user32.GetAsyncKeyState
        return {n for n, vk in voice.VK.items() if get(vk) & 0x8000}

    def _special(self):
        get = ctypes.windll.user32.GetAsyncKeyState
        return "esc" if get(0x1B) & 0x8000 else "none" if (get(0x2E) | get(0x08)) & 0x8000 else ""

    def capture(self, key):
        if self._capture:
            self._end_capture()
        privacy.capturing.set()                              # the current keys do nothing while he picks a new one
        self._capture = {"key": key, "until": time.time() + 10, "picked": None, "armed": False}
        self.widgets[key][0].configure(text="Press a key...", text_color=ACCENT, border_color=ACCENT)
        can_clear = key == "audio.mic_hotkey"
        self.tell("Press the key you want. Esc = cancel." + (" Delete = no key." if can_clear else ""), ACCENT)
        self._capture_tick()

    def _capture_tick(self):
        cap = self._capture
        if not cap:
            return
        down, special = self._down(), self._special()
        if cap["picked"] is not None:                        # saved on release, or the new key would act at once
            if not down and not special:
                key, name = cap["key"], cap["picked"]
                self._end_capture()
                why = key_problem(key, name)
                self.tell(why, WARN) if why else self.save(key, name)
                return
        elif not cap["armed"]:
            cap["armed"] = not down and not special
        elif special == "esc" or time.time() > cap["until"]:
            self._end_capture()
            self.tell("Key not changed.", DIM)
            return
        elif special == "none" and cap["key"] == "audio.mic_hotkey":
            cap["picked"] = ""
        elif down:
            cap["picked"] = next((n for n in voice.VK if n in down and n not in ("xbutton1", "xbutton2")), None)
        self.app.after(25, self._capture_tick)

    def _end_capture(self):
        self._capture = None
        self.app.after(200, lambda: None if self._capture else privacy.capturing.clear())
        self.load()

    # ------------------------------------------------------------ searching
    def filter(self, text):
        words = text.lower().split()
        shown = set()
        for card, i, lab, w, hay in self.rows:
            hit = all(x in hay for x in words)
            for part, col in ((lab, 0), (w, 1)):
                if part is not None:
                    part.grid() if hit else part.grid_remove()
            if hit:
                shown.add(card)
        for n, card in enumerate(self.cards):
            card.grid(row=n, column=0, sticky="ew", padx=(6, 10), pady=6) if card in shown else card.grid_remove()
        self.empty.grid_remove() if shown else self.empty.grid(row=99, column=0, pady=30)
        try:
            self.body._parent_canvas.yview_moveto(0)
        except Exception:
            pass

    def show(self, key):
        """Open the page at one setting (from the quick search)."""
        label = next(lab for _, rows in SECTIONS for k, lab, _ in rows if k == key)
        self.search.delete(0, "end"); self.search.insert(0, label.split(" (")[0])
        self.filter(self.search.get())
