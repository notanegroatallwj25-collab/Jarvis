"""The setup window: the first thing a new user sees. Name, AI keys, microphone, parts, done. Open it again: python jarvis.py --setup"""
import threading
import customtkinter as ctk
from core import config, keys
from ui import theme
from ui.keys_panel import KeysPanel
from ui.theme import c
P = theme.P
STEPS = ["You", "Brains", "Talking", "Parts", "Ready"]
LISTEN = [("wake_word", "When I say \"Hey Jarvis\"", "Best for most people. Until then nothing you say is written down."),
          ("push_to_talk", "Only while I hold a key", "Hold F9 while you speak. You can choose another key in Settings."),
          ("always", "Always, in a quiet room", "He listens to every sentence and decides if it was for him. Uses more power."),
          ("off", "No microphone, I type", "You can switch it on later in Settings.")]
PARTS = [("life", "My life", "Habits, goals, money and gym, only on this PC"), ("chess", "Chess", "Play and learn against a real chess engine"),
         ("prayer", "Prayer times", "Islamic prayer times for your city, with reminders"), ("football", "Football", "Live scores, fixtures and your clubs"),
         ("minecraft", "Minecraft", "Jarvis joins your world as a player (needs Node.js)")]


def needed():
    return not config.get("setup.done", True)


class Setup(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode(theme.MODE)
        theme.load_fonts()
        self.title("Jarvis setup")
        self.geometry("900x700"); self.minsize(820, 600)
        self.configure(fg_color=P["BG"])
        try:
            import os
            self.iconbitmap(os.path.join(theme.ASSETS, "jarvis.ico"))
        except Exception:
            pass
        self.finished, self.at, self.place = False, 0, None
        self.v = {"name": ctk.StringVar(value=str(config.get("user_name", "") or "")), "address": ctk.StringVar(value=str(config.get("style.address", "sir"))),
                  "listen": ctk.StringVar(value=str(config.get("audio.listen_mode", "wake_word")) if config.get("audio.microphone", True) else "off"),
                  "city": ctk.StringVar(value=str(config.get("secretary.city", "") or "")),
                  "ask": ctk.BooleanVar(value=config.get("permissions.ask", "all") == "all"), "startup": ctk.BooleanVar(value=False)}
        self.parts = {k: ctk.BooleanVar(value=config.feature(k)) for k, _, _ in PARTS}
        self.grid_columnconfigure(0, weight=1); self.grid_rowconfigure(1, weight=1)
        self.dots = ctk.CTkLabel(self, text="", text_color=P["DIM"], font=ctk.CTkFont(theme.FONT, 13))
        self.dots.grid(row=0, column=0, sticky="w", padx=34, pady=(22, 0))
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew", padx=30, pady=(4, 8))
        low = ctk.CTkFrame(self, fg_color="transparent")
        low.grid(row=2, column=0, sticky="ew", padx=34, pady=(0, 22))
        self.back = ctk.CTkButton(low, text="Back", width=100, height=42, corner_radius=12, fg_color=P["PANEL2"], hover_color=P["LINE"], text_color=P["TEXT"],
                                  command=lambda: self.go(self.at - 1))
        self.back.pack(side="left")
        self.next = ctk.CTkButton(low, text="Next", width=190, height=42, corner_radius=12, fg_color=P["ACCENT2"], hover_color=P["ACCENT"],
                                  text_color=c("#06202a"), font=ctk.CTkFont(theme.FONT, 15, "bold"), command=self.forward)
        self.next.pack(side="right")
        self.note = ctk.CTkLabel(low, text="", text_color=P["WARN"], font=ctk.CTkFont(theme.FONT, 13), wraplength=440, justify="left")
        self.note.pack(side="left", padx=18)
        self.go(0)

    # ------------------------------------------------------------ pieces
    def _head(self, title, sub):
        ctk.CTkLabel(self.body, text=title, text_color=P["TEXT"], font=ctk.CTkFont(theme.FONT, 28, "bold")).pack(anchor="w", padx=4)
        ctk.CTkLabel(self.body, text=sub, text_color=P["DIM"], font=ctk.CTkFont(theme.FONT, 14), wraplength=800, justify="left").pack(anchor="w", padx=4, pady=(2, 14))

    def _label(self, text):
        ctk.CTkLabel(self.body, text=text, text_color=P["TEXT"], font=ctk.CTkFont(theme.FONT, 14, "bold")).pack(anchor="w", padx=4, pady=(12, 4))

    def _entry(self, var, hint):
        e = ctk.CTkEntry(self.body, textvariable=var, placeholder_text=hint, width=420, height=40, corner_radius=10, fg_color=P["PANEL2"], border_color=P["LINE"],
                         text_color=P["TEXT"], font=ctk.CTkFont(theme.FONT, 14))
        e.pack(anchor="w", padx=4)
        return e

    def _switch(self, parent, var, title, sub):
        row = ctk.CTkFrame(parent, fg_color=P["PANEL2"], corner_radius=12)
        row.pack(fill="x", pady=3)
        ctk.CTkSwitch(row, text="", variable=var, width=46, progress_color=P["GOOD"], button_color=P["TEXT"]).pack(side="right", padx=12)
        ctk.CTkLabel(row, text=title, text_color=P["TEXT"], font=ctk.CTkFont(theme.FONT, 14, "bold")).pack(side="left", padx=(14, 8), pady=8)
        ctk.CTkLabel(row, text=sub, text_color=P["DIM"], font=ctk.CTkFont(theme.FONT, 12)).pack(side="left")

    # ------------------------------------------------------------ pages
    def go(self, n):
        self.at = max(0, min(n, len(STEPS) - 1))
        for w in self.body.winfo_children():
            w.destroy()
        self.note.configure(text="", text_color=P["WARN"])
        self.dots.configure(text="      ".join(("●  " if i == self.at else "✓  " if i < self.at else "○  ") + s for i, s in enumerate(STEPS)))
        self.back.configure(state="normal" if self.at else "disabled")
        self.next.configure(text="Start Jarvis" if self.at == len(STEPS) - 1 else "Next", state="normal")
        (self.p_you, self.p_brains, self.p_talk, self.p_parts, self.p_ready)[self.at]()

    def p_you(self):
        self._head("Hello. I'm Jarvis.", "Your assistant for this PC: talk or type, in English or Arabic. This takes about two minutes, "
                   "and you can change everything later in Settings.")
        self._label("What is your name?")
        self._entry(self.v["name"], "Your first name").focus_set()
        self._label("What should I call you?")
        for value, text in (("sir", "Sir"), ("ma'am", "Ma'am"), ("name", "Just my name")):
            ctk.CTkRadioButton(self.body, text=text, variable=self.v["address"], value=value, text_color=P["TEXT"], fg_color=P["ACCENT2"],
                               font=ctk.CTkFont(theme.FONT, 14)).pack(anchor="w", padx=8, pady=5)

    def p_brains(self):
        self._head("Give me a brain", "I think with AI services, using your own key. One free Gemini key is enough to start. With two or three, "
                   "the next one answers when one is used up. Your questions go to the service that answers them; free plans may use them for "
                   "training. Press Get a key, sign in, copy the key, paste it here.")
        area = ctk.CTkScrollableFrame(self.body, fg_color="transparent", scrollbar_button_color=P["LINE"])
        area.pack(fill="both", expand=True)
        self.keys = KeysPanel(area, changed=lambda: self.note.configure(text=""))
        self.keys.pack(fill="x")

    def p_talk(self):
        self._head("When should I listen?", "Your voice is turned into text on this PC, not in the cloud. The first start downloads the speech recognizer "
                   "(about 0.5 GB, or 1.6 GB with an NVIDIA graphics card). You can type to me meanwhile.")
        for value, title, sub in LISTEN:
            row = ctk.CTkFrame(self.body, fg_color=P["PANEL2"], corner_radius=12)
            row.pack(fill="x", pady=4)
            ctk.CTkRadioButton(row, text=title, variable=self.v["listen"], value=value, text_color=P["TEXT"], fg_color=P["ACCENT2"],
                               font=ctk.CTkFont(theme.FONT, 14, "bold")).pack(anchor="w", padx=14, pady=(10, 0))
            ctk.CTkLabel(row, text=sub, text_color=P["DIM"], font=ctk.CTkFont(theme.FONT, 12)).pack(anchor="w", padx=44, pady=(0, 8))

    def p_parts(self):
        self._head("What do you want to use?", "Parts you leave out are hidden. Fewer parts also make me a little sharper.")
        for k, title, sub in PARTS:
            self._switch(self.body, self.parts[k], title, sub)
        self._label("Your city (for the weather and prayer times)")
        self._entry(self.v["city"], "For example Amman, London, Toronto")
        ctk.CTkFrame(self.body, fg_color="transparent", height=10).pack()
        self._switch(self.body, self.v["ask"], "Ask me first", "before using the mouse, keyboard and files. Dangerous things always ask.")
        self._switch(self.body, self.v["startup"], "Start with Windows", "")

    def p_ready(self):
        name = self.v["name"].get().strip()
        self._head(f"Ready{', ' + name if name else ''}.", "Some things to try first:")
        talk = "" if self.v["listen"].get() in ("off", "push_to_talk") else "Hey Jarvis, "
        for text in ("make me a space game", "what's on my screen?", "research the best laptops under 800 dollars", "remind me in 10 minutes to stretch",
                     "tidy up my Downloads folder", "open YouTube and play some music"):
            row = ctk.CTkFrame(self.body, fg_color=P["PANEL2"], corner_radius=12)
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text=f"\"{talk}{text}\"", text_color=P["TEXT"], font=ctk.CTkFont(theme.FONT, 14)).pack(anchor="w", padx=14, pady=8)
        ctk.CTkLabel(self.body, text="Say stop, press Esc twice, or press the red STOP button to stop anything I do.\n"
                     "Closing the window keeps me in the tray next to the clock; Quit ends me.", text_color=P["DIM"], justify="left",
                     font=ctk.CTkFont(theme.FONT, 13)).pack(anchor="w", padx=4, pady=12)

    # ------------------------------------------------------------ forward
    def forward(self):
        if self.at == 1:
            waiting = [s for s in self.keys.rows if self.keys.typed(s)]
            if waiting:
                self.note.configure(text="Press Test and save for the key you pasted.")
                return
            if not keys.any_brain() and self.next.cget("text") != "Continue without":
                self.note.configure(text="Without a key I can only do simple commands. You can add one later in Settings.")
                self.next.configure(text="Continue without")
                return
        if self.at == 3 and self.v["city"].get().strip() and (self.place or [""])[0] != self.v["city"].get().strip():
            self._find_city()
            return
        if self.at == 3 and self.parts["prayer"].get() and not self.v["city"].get().strip():
            self.note.configure(text="Prayer times need your city.")
            return
        if self.at < len(STEPS) - 1:
            self.go(self.at + 1)
            return
        try:
            self.save()
        except Exception as e:
            self.note.configure(text=f"I could not save the settings: {e}", text_color=P["BAD"])
            return
        self.finished = True
        self.destroy()

    def _find_city(self):
        typed, box = self.v["city"].get().strip(), {}
        self.next.configure(state="disabled", text="Looking it up...")

        def work():
            try:
                from core import prayer
                box["r"] = prayer.lookup_city(typed)
            except ValueError:
                box["why"] = "I could not find that city. Write it in English, or try a bigger one nearby."
            except Exception:
                box["why"] = "I could not look up the city (no internet?). Try again, or leave it empty for now."
        th = threading.Thread(target=work, daemon=True)
        th.start()

        def wait():
            if th.is_alive():
                self.after(100, wait)
            elif box.get("r"):
                self.place = (typed, box["r"])
                self.go(self.at + 1)
                self.note.configure(text=f"City: {box['r'][0]}", text_color=P["GOOD"])
            else:
                self.next.configure(state="normal", text="Next")
                self.note.configure(text=box["why"])
        wait()

    def values(self):
        """What will be written to config.yaml."""
        listen = self.v["listen"].get()
        out = {"user_name": self.v["name"].get().strip(), "style.address": self.v["address"].get(), "audio.microphone": listen != "off",
               "permissions.ask": "all" if self.v["ask"].get() else "important", "setup.done": True}
        if listen != "off":
            out["audio.listen_mode"] = listen
            out["conversation.mode"] = "wake" if listen == "wake_word" else "open"
        out.update({f"features.{k}": bool(v.get()) for k, v in self.parts.items()})
        if self.place and self.v["city"].get().strip():
            name, lat, lon, tz = self.place[1]
            out.update({"secretary.city": name.split(",")[0], "prayer.city": name, "prayer.latitude": round(float(lat), 4),
                        "prayer.longitude": round(float(lon), 4), "prayer.timezone": tz})
            country = name.rsplit(",", 1)[-1].strip().lower()
            method = {"jordan": "jordan", "palestine": "jordan", "egypt": "egypt", "saudi arabia": "makkah", "pakistan": "karachi", "india": "karachi",
                      "bangladesh": "karachi", "united states": "isna", "canada": "isna"}.get(country)
            if method:
                out["prayer.method"] = method
        return out

    def save(self):
        config.save_values(self.values())
        if self.v["startup"].get():
            from core import shortcuts
            shortcuts.set_on("Startup", True)


def run():
    """True when he finished it."""
    w = Setup()
    w.mainloop()
    return w.finished
