"""JARVIS desktop window, floating orb and system-tray icon.   Started with:  python jarvis.py --gui

Window close (X) hides Jarvis to the tray; he keeps listening. Tray icon: left-click = show/hide, right-click = menu.
Floating orb: click = show/hide window, drag = move, right-click = menu."""
import datetime, math, os, queue, re, threading, time, traceback
import tkinter as tk
import customtkinter as ctk
from core import config, events, memory, voice, brain, permissions, llm, moods
from core import tool_registry as registry
from core.config import ROOT
from ui import theme
from ui.theme import c, t
theme.load_fonts()
BG, PANEL, PANEL2, LINE = theme.P["BG"], theme.P["PANEL"], theme.P["PANEL2"], theme.P["LINE"]
ACCENT, ACCENT2, TEXT, DIM = theme.P["ACCENT"], theme.P["ACCENT2"], theme.P["TEXT"], theme.P["DIM"]
VIOLET, USER_BUBBLE, CARD = theme.P["VIOLET"], theme.P["USER_BUBBLE"], theme.P["CARD"]
GOOD, WARN, BAD = theme.P["GOOD"], theme.P["WARN"], theme.P["BAD"]
FONT, TITLE_FONT = theme.FONT, theme.TITLE_FONT

# ---------------------------------------------------------------- look
COLORS = {"starting": c("#64748b"), "listening": GOOD, "ready": GOOD, "thinking": WARN, "speaking": ACCENT, "muted": BAD,
          "stopped": BAD}
PULSE = {"starting": (0.05, 1), "listening": (0.05, 2), "thinking": (0.25, 4), "speaking": (0.32, 7),
         "muted": (0.0, 0), "stopped": (0.0, 0)}
KEY = "#010203"           # this exact colour becomes transparent (makes the orb round)
NAV = [("Chat", "💬"), ("Plan & Jobs", "🗂"), ("Activity", "📈"), ("Memory", "🧠"), ("Files", "📁"),
       ("System", "🖥"), ("Prayer", "🕌"), ("Football", "⚽"), ("Life", "✦"), ("Monitor", "📡"), ("Tools & Plugins", "🧩"), ("Brains", "🔋"), ("Settings", "⚙")]
SUBTITLES = {"Chat": "Type to him" if not config.get("audio.microphone", True) else "Talk or type: he listens all the time" if voice.listen_mode() == "always"
             else "Say Hey Jarvis, or type" if voice.listen_mode() == "wake_word" else "Hold your key while you talk, or type", "Plan & Jobs": "What he is working on, step by step",
             "Activity": "Every action he takes, as it happens", "Memory": "What he remembers about you",
             "Tools & Plugins": "Everything he can do", "Settings": "Every change is saved at once",
             "Brains": "What is left today on every free AI",
             "Files": "Organize a folder: preview first, then Confirm. Undo puts it all back",
             "System": "Live: CPU, memory, network, GPU, disks and the busiest programs",
             "Prayer": "Today's prayer times, countdown, and what you have prayed",
             "Monitor": "Prices, news and pages Jarvis watches for you",
             "Life": "Habits, goals, money and gym, kept on this PC",
             "Football": "Live scores, fixtures, your clubs, official ways to watch"}
# parts he switched off (Settings, Parts of Jarvis) have no page
NAV = [(n, i) for n, i in NAV if config.feature({"Prayer": "prayer", "Football": "football", "Life": "life"}.get(n, ""))]
BRAND = str(config.get("ui.brand", "") or "")
STATE_LOOK = {"ready": ("Ready", GOOD), "busy": ("Busy", WARN), "out": ("Used up today", BAD),
              "unusable": ("Not usable", c("#64748b"))}
SUGGESTIONS = ["Make me a space game", "How is my PC doing?", "Remind me in 10 minutes to stretch",
               f"What's the weather in {config.get('secretary.city') or 'London'}?"]
STATUS_ICON = {"todo": "○", "doing": "◔", "done": "●", "failed": "✕", "skipped": "–"}
def _mix(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(x + (y - x) * t):02x}" for x, y in zip(a, b))


def answer_text(text):
    """The answer without the little fillers he says while working."""
    return re.sub(r"^((Let me think about that\.|On it, sir\.|دعني أفكر\.|حاضر\.)\s*)+", "", text).strip() or text


class Reactor:
    """Animated rings drawn on a canvas: the colour shows the state, the pulse shows activity."""
    def __init__(self, canvas, size, bg):
        self.c, self.s, self.bg = canvas, size, bg
        s = size
        self.glow = [canvas.create_oval(0, 0, 0, 0, outline="", width=0) for _ in range(3)]
        self.ring = canvas.create_oval(s * .12, s * .12, s * .88, s * .88, outline=ACCENT, width=3)
        self.arcs = [canvas.create_arc(s * .2, s * .2, s * .8, s * .8, start=i * 120, extent=70, style="arc",
                                       outline=ACCENT, width=4) for i in range(3)]
        self.core = canvas.create_oval(s * .36, s * .36, s * .64, s * .64, fill=ACCENT, outline="")
        self.angle = 0.0

    def draw(self, color, grow, spin):
        s, c = self.s, self.c
        self.angle = (self.angle + spin) % 360
        for i, g in enumerate(self.glow):
            r = s * (.30 + .06 * i) + grow * (1 + i)
            c.coords(g, s / 2 - r, s / 2 - r, s / 2 + r, s / 2 + r)
            c.itemconfigure(g, fill=_mix(self.bg, color, 0.10 / (i + 1)))
        c.itemconfigure(self.ring, outline=_mix(self.bg, color, 0.7))
        for i, a in enumerate(self.arcs):
            c.itemconfigure(a, outline=color, start=self.angle + i * 120)
        r = s * .14 + grow * .8
        c.coords(self.core, s / 2 - r, s / 2 - r, s / 2 + r, s / 2 + r)
        c.itemconfigure(self.core, fill=color)


class Orb(tk.Toplevel):
    """Small always-on-top reactor. Click: show/hide window. Drag: move. Right-click: menu."""
    SIZE = 84

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=KEY)
        try:
            self.wm_attributes("-transparentcolor", KEY)
        except tk.TclError:
            pass
        s = self.SIZE
        self.geometry(f"{s}x{s}+{self.winfo_screenwidth() - s - 28}+{self.winfo_screenheight() - s - 96}")
        self.c = tk.Canvas(self, width=s, height=s, bg=KEY, highlightthickness=0)
        self.c.pack()
        self.c.create_oval(2, 2, s - 2, s - 2, fill=BG, outline=LINE)
        self.reactor = Reactor(self.c, s, BG)
        self._moved, self._off = False, (0, 0)
        self.c.bind("<ButtonPress-1>", self._press)
        self.c.bind("<B1-Motion>", self._drag)
        self.c.bind("<ButtonRelease-1>", self._release)
        self.menu = tk.Menu(self, tearoff=0, bg=PANEL, fg=TEXT, activebackground=PANEL2)
        self.menu.add_command(label="Show / hide window", command=app.toggle_window)
        self.menu.add_command(label="Mute / unmute microphone", command=app._toggle_mic)
        self.menu.add_command(label="STOP current task", command=app._stop)
        self.menu.add_separator()
        self.menu.add_command(label="Hide this orb", command=self.withdraw)
        self.menu.add_command(label="Quit Jarvis", command=app.quit_app)
        self.c.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))

    def _press(self, e):
        self._moved, self._off = False, (e.x, e.y)

    def _drag(self, e):
        self._moved = True
        self.geometry(f"+{e.x_root - self._off[0]}+{e.y_root - self._off[1]}")

    def _release(self, e):
        if not self._moved:
            self.app.toggle_window()


class App(ctk.CTk):
    def __init__(self, start_assistant):
        super().__init__()
        global TITLE_FONT
        ctk.set_appearance_mode(theme.MODE)
        ctk.set_default_color_theme("blue")
        TITLE_FONT = theme.title_font_name()
        self.title(f"J.A.R.V.I.S · {BRAND}" if BRAND else "J.A.R.V.I.S")
        try:
            self._icon = tk.PhotoImage(file=os.path.join(theme.ASSETS, "icon-192.png"))
            self.iconphoto(True, self._icon)
        except Exception:
            pass
        self.geometry("1180x760")
        self.minsize(960, 620)
        self.configure(fg_color=BG)
        self.q = queue.Queue()
        self.state_name, self.phase, self.hidden = "starting", 0.0, False
        self._last_jarvis = None
        self._plan_widgets = []
        events.gui_active = True
        events.gui_clicker = self._remote_click
        events.gui_hide = lambda: self.after(0, self._hide_for_screen_task)
        events.gui_window = self._window_command
        events.subscribe(lambda kind, data: self.q.put((kind, data)))
        self._question, self._palette, self._question_number = "", None, None
        self._build()
        self.bind_all("<Control-KeyPress>", self._ctrl_key)
        self.orb = Orb(self)
        self.tray = None
        self._start_tray()
        threading.Thread(target=self._run_assistant, args=(start_assistant,), daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self.toggle_window)      # X hides to the tray
        self.after(100, self._poll)
        self.after(50, self._animate)
        self.after(2000, self._refresh_side)

    # ---------------------------------------------------------------- layout
    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        side = ctk.CTkFrame(self, width=236, corner_radius=0, fg_color=PANEL, border_width=0)
        side.grid(row=0, column=0, rowspan=3, sticky="nsw")
        side.grid_propagate(False)
        # the bottom buttons are placed first, so nothing above them can ever push STOP out of sight
        low = ctk.CTkFrame(side, fg_color="transparent")
        low.pack(side="bottom", fill="x", padx=16, pady=(0, 14))
        self.stop_btn = ctk.CTkButton(side, text="■   " + t("STOP"), height=50, corner_radius=14, fg_color=c("#dc2626"),
                                      hover_color=c("#ef4444"), font=ctk.CTkFont(TITLE_FONT, 15), command=self._stop)
        self.stop_btn.pack(side="bottom", padx=16, pady=(6, 8), fill="x")
        ctk.CTkButton(low, text="Hide", height=30, corner_radius=10, fg_color=PANEL2, text_color=DIM,
                      hover_color=LINE, font=ctk.CTkFont(FONT, 12), command=self.toggle_window).pack(
                          side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(low, text="Quit", height=30, corner_radius=10, fg_color=PANEL2, text_color=DIM,
                      hover_color=c("#3a1d24"), font=ctk.CTkFont(FONT, 12), command=self.quit_app).pack(
                          side="left", expand=True, fill="x", padx=(4, 0))

        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(fill="x", padx=18, pady=(18, 0))
        mark = theme.logo(30) if theme.STYLE == "mylifeos" else None
        if mark:
            ctk.CTkLabel(brand, text="", image=mark).pack(side="left", padx=(0, 8))
        names = ctk.CTkFrame(brand, fg_color="transparent")
        names.pack(side="left")
        row = ctk.CTkFrame(names, fg_color="transparent")
        row.pack(anchor="w")
        ctk.CTkLabel(row, text="J.A.R.V.I.S", font=ctk.CTkFont(TITLE_FONT, 19), text_color=TEXT, height=22).pack(side="left")
        ctk.CTkLabel(row, text=" AI", font=ctk.CTkFont(TITLE_FONT, 19), text_color=ACCENT, height=22).pack(side="left")
        if theme.STYLE == "mylifeos":
            ctk.CTkLabel(names, text=BRAND or "YOUR ASSISTANT", font=ctk.CTkFont(FONT, 10, "bold"), text_color=theme.GRADIENT[0],
                         height=14).pack(anchor="w")
        self.ring = tk.Canvas(side, width=132, height=132, bg=PANEL, highlightthickness=0)
        self.ring.pack(pady=(10, 0))
        self._ring_shown = True
        self.bind("<Configure>", self._fit_side, add="+")
        self.reactor = Reactor(self.ring, 132, PANEL)
        self.status = ctk.CTkLabel(side, text="Starting...", font=ctk.CTkFont(TITLE_FONT, 17), text_color=TEXT)
        self.status.pack()
        self.task = ctk.CTkLabel(side, text="", wraplength=200, text_color=DIM, font=ctk.CTkFont(FONT, 11),
                                 justify="center", height=30)
        self.task.pack(pady=(0, 8))

        self.nav_buttons = {}
        for name, icon in NAV:
            b = ctk.CTkButton(side, text=f"  {icon}   {t(name)}", anchor="w", height=34, corner_radius=10,
                              fg_color="transparent", text_color=DIM, hover_color=PANEL2,
                              font=ctk.CTkFont(FONT, 13), command=lambda n=name: self._go(n))
            b.pack(fill="x", padx=12, pady=1)
            self.nav_buttons[name] = b

        self.brain_title = ctk.CTkLabel(side, text="BRAIN", text_color=c("#5b6478"), font=ctk.CTkFont(FONT, 10, "bold"))
        self.brain_title.pack(anchor="w", padx=22, pady=(14, 2))
        self.brain_seg = ctk.CTkSegmentedButton(side, values=["Auto", "Smart"], command=self._set_brain,
                                                selected_color=ACCENT2, selected_hover_color=ACCENT,
                                                unselected_color=PANEL2, unselected_hover_color=LINE,
                                                font=ctk.CTkFont(FONT, 12), height=30, corner_radius=10,
                                                fg_color=PANEL2)
        self.brain_seg.set("Smart" if config.get("router.default_tier") == "smart" else "Auto")
        self.brain_seg.pack(padx=16, pady=2, fill="x")
        # live bar: how many brains of each tier are ready now (click = the Brains page)
        self.models_box = ctk.CTkFrame(side, fg_color="transparent", cursor="hand2")
        self.models_box.pack(padx=18, pady=(8, 0), fill="x")
        self.tier_bars = {}
        for tier in ("fast", "smart"):
            row = ctk.CTkFrame(self.models_box, fg_color="transparent", cursor="hand2")
            row.pack(fill="x", pady=1)
            name = ctk.CTkLabel(row, text=tier, width=40, anchor="w", text_color=DIM, font=ctk.CTkFont(FONT, 11))
            name.pack(side="left")
            bar = ctk.CTkProgressBar(row, height=6, corner_radius=3, fg_color=LINE, progress_color=GOOD)
            bar.set(0)
            bar.pack(side="left", fill="x", expand=True, padx=(2, 6))
            num = ctk.CTkLabel(row, text="–", width=38, anchor="e", text_color=DIM, font=ctk.CTkFont("Consolas", 10))
            num.pack(side="left")
            for w in (row, name, bar, num):
                w.bind("<Button-1>", lambda e: self._go("Brains"))
            self.tier_bars[tier] = (bar, num)
        # one switch for everything that runs on its own (schedules, briefing, reminders, alerts)
        from core import background
        self.bg_switch = ctk.CTkSwitch(side, text=t("Background on"), command=self._toggle_background,
                                       progress_color=GOOD, button_color=TEXT, text_color=DIM,
                                       font=ctk.CTkFont(FONT, 12))
        self.bg_switch.pack(side="bottom", padx=18, pady=(4, 0), anchor="w", after=self.stop_btn)   # always in sight
        self._show_background(background.is_paused())
        # the active mood, beside it: always in sight, a click shows all of them
        self.mood_btn = ctk.CTkButton(self.bg_switch.master, text="●  Normal", width=112, height=28, corner_radius=14, fg_color=PANEL2,
                                      hover_color=LINE, text_color=DIM, font=ctk.CTkFont(FONT, 12), command=self._mood_menu)
        self.mood_btn.place(in_=self.bg_switch, relx=1.0, rely=0.5, x=14, anchor="w")
        self._show_mood({"key": moods.active().key})

        # header: page title on the left, live status pills on the right
        head = ctk.CTkFrame(self, fg_color="transparent", height=64)
        head.grid(row=0, column=1, sticky="ew", padx=(22, 18), pady=(14, 0))
        head.grid_columnconfigure(0, weight=1)
        titles = ctk.CTkFrame(head, fg_color="transparent")
        titles.grid(row=0, column=0, sticky="w")
        self.page_title = ctk.CTkLabel(titles, text="Chat", font=ctk.CTkFont(TITLE_FONT, 24), text_color=TEXT)
        self.page_title.pack(anchor="w")
        self.page_sub = ctk.CTkLabel(titles, text=SUBTITLES["Chat"], font=ctk.CTkFont(FONT, 12), text_color=DIM)
        self.page_sub.pack(anchor="w")
        pills = ctk.CTkFrame(head, fg_color="transparent")
        pills.grid(row=0, column=1, sticky="e")
        ctk.CTkButton(pills, text="🔍  Ctrl+K", width=88, height=30, corner_radius=14, fg_color=PANEL2, hover_color=LINE,
                      text_color=DIM, font=ctk.CTkFont(FONT, 12), command=self._open_palette).pack(side="left", padx=4)
        self.prayer_lbl = ctk.CTkLabel(pills, text="", text_color=ACCENT, fg_color=PANEL2, corner_radius=14, height=30,
                                       font=ctk.CTkFont(FONT, 12), cursor="hand2")
        if any(n == "Prayer" for n, _ in NAV):
            self.prayer_lbl.pack(side="left", padx=4, ipadx=10)
        self.prayer_lbl.bind("<Button-1>", lambda e: self._go("Prayer"))
        self.perm_label = ctk.CTkLabel(pills, text="", text_color=WARN, font=ctk.CTkFont(FONT, 11),
                                       fg_color="transparent", corner_radius=12)
        self.perm_label.pack(side="left", padx=4)
        self.model_label = ctk.CTkLabel(pills, text="", text_color=DIM, font=ctk.CTkFont(FONT, 11), fg_color="transparent",
                                        corner_radius=12, height=28)
        self.model_label.pack(side="left", padx=4, ipadx=10)
        self.state_pill = ctk.CTkLabel(pills, text="●  Starting", text_color=COLORS["starting"], fg_color=PANEL2,
                                       font=ctk.CTkFont(FONT, 12, "bold"), corner_radius=14, height=30)
        self.state_pill.pack(side="left", padx=4, ipadx=12)
        self.mic_btn = ctk.CTkButton(pills, text="🎙  Mic on" if voice.microphone_open else "⌨  No mic", width=96, height=30, corner_radius=14, fg_color=PANEL2,
                                     hover_color=LINE, text_color=TEXT, font=ctk.CTkFont(FONT, 12),
                                     command=self._toggle_mic)
        self.mic_btn.pack(side="left", padx=(4, 0))

        # approval card (hidden until needed)
        self.approval = ctk.CTkFrame(self, fg_color=c("#3a2a05"), corner_radius=14, border_width=1, border_color=WARN)
        self.approval.grid_columnconfigure(0, weight=1)
        self.approval_title = ctk.CTkLabel(self.approval, text="", font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT,
                                           anchor="w", justify="left", wraplength=640)
        self.approval_title.grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")
        self.approval_hint = ctk.CTkLabel(self.approval, text="", text_color=DIM, anchor="w")
        self.approval_hint.grid(row=1, column=0, padx=16, pady=(0, 8), sticky="w")
        self.approval_details = ctk.CTkTextbox(self.approval, height=150, fg_color=c("#0b0f15"), text_color=c("#d1d5db"),
                                               font=ctk.CTkFont("Consolas", 12), corner_radius=8, wrap="none")
        btns = ctk.CTkFrame(self.approval, fg_color="transparent")
        btns.grid(row=0, column=1, rowspan=2, padx=12, pady=10)
        ctk.CTkButton(btns, text="Approve", width=100, height=36, corner_radius=18, fg_color=c("#15803d"), hover_color=GOOD,
                      command=lambda: permissions.gui_answer(True, self._question_number)).pack(side="left", padx=4)
        ctk.CTkButton(btns, text="Deny", width=100, height=36, corner_radius=18, fg_color=c("#b91c1c"), hover_color=BAD,
                      command=lambda: permissions.gui_answer(False, self._question_number)).pack(side="left", padx=4)

        self.tabs = ctk.CTkTabview(self, fg_color=CARD, corner_radius=18, border_width=1, border_color=LINE)
        self.tabs.grid(row=2, column=1, sticky="nsew", padx=(22, 18), pady=(10, 18))
        for name, _ in NAV:
            self.tabs.add(name)
        try:
            self.tabs._segmented_button.grid_forget()        # the side navigation replaces the tab bar
        except Exception:
            pass
        self._build_chat(self.tabs.tab("Chat"))
        self._build_plan(self.tabs.tab("Plan & Jobs"))
        self._build_activity(self.tabs.tab("Activity"))
        self._build_memory(self.tabs.tab("Memory"))
        from ui import pages
        self.files_page = pages.FilesPage(self, self.tabs.tab("Files"))
        self.system_page = pages.SystemPage(self, self.tabs.tab("System"))
        there = {n for n, _ in NAV}                      # (parts switched off have no page)
        self.prayer_page = pages.PrayerPage(self, self.tabs.tab("Prayer")) if "Prayer" in there else None
        self.football_page = pages.FootballPage(self, self.tabs.tab("Football")) if "Football" in there else None
        self.life_page = pages.LifePage(self, self.tabs.tab("Life")) if "Life" in there else None
        self.monitor_page = pages.MonitorPage(self, self.tabs.tab("Monitor"))
        if self.prayer_page or self.football_page or self.life_page:
            self._prayer_tick()
        self._build_tools(self.tabs.tab("Tools & Plugins"))
        self._build_brains(self.tabs.tab("Brains"))
        self._build_settings(self.tabs.tab("Settings"))
        self._go("Chat")

    def _fit_side(self, e=None):
        """Short window: hide the big circle so the brain switch and the bars keep their room above STOP."""
        want = self.winfo_height() >= 900
        if want != self._ring_shown and hasattr(self, "tabs"):
            self._ring_shown = want
            if want:
                self.ring.pack(pady=(10, 0), before=self.status)
            else:
                self.ring.pack_forget()
            if want:
                self.brain_title.pack(anchor="w", padx=22, pady=(14, 2), before=self.brain_seg)
            else:
                self.brain_title.pack_forget()
            self.brain_seg.pack_configure(pady=2 if want else (10, 2))
            for b in self.nav_buttons.values():       # and slimmer page buttons: the switches below them must stay in sight
                b.configure(height=34 if want else 24)
                b.pack_configure(pady=1 if want else 0)

    def _go(self, name):
        self.tabs.set(name)
        for n, b in self.nav_buttons.items():
            on = n == name
            b.configure(fg_color=PANEL2 if on else "transparent", text_color=TEXT if on else DIM)
        self.page_title.configure(text=t(name))
        self.page_sub.configure(text=SUBTITLES.get(name, ""))
        if name == "Prayer" and getattr(self, "prayer_page", None):
            self.prayer_page.refresh()
        if name == "Football" and getattr(self, "football_page", None):
            self.football_page.refresh()
        if name == "Life" and getattr(self, "life_page", None):
            self.life_page.refresh()
        if name == "Monitor" and getattr(self, "monitor_page", None):
            self.monitor_page.refresh()
        if getattr(self, "system_page", None):
            self.system_page.start() if name == "System" else self.system_page.stop()
        try:
            if name == "Memory":
                self._mem_refresh()
            elif name == "Tools & Plugins":
                self._tools_refresh()
            elif name == "Brains":
                self._brains_refresh()
            elif name == "Settings":
                self.settings_page.load()
        except Exception:
            pass

    def _ctrl_key(self, e):
        if e.keycode == 75:                       # the K key, also with the Arabic keyboard layout
            self._open_palette()
            return "break"

    def _open_palette(self):
        from ui.palette import Palette
        if self._palette is not None:
            self._palette.close()
            return
        self._palette = Palette(self)

    def _build_chat(self, tab):
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(0, weight=1)
        self.chat = ctk.CTkScrollableFrame(tab, fg_color=CARD, corner_radius=0,
                                           scrollbar_button_color=LINE, scrollbar_button_hover_color=c("#33405a"))
        self.chat.grid(row=0, column=0, sticky="nsew", padx=2, pady=(2, 8))
        self._welcome()
        bar = ctk.CTkFrame(tab, fg_color=PANEL2, corner_radius=26, border_width=1, border_color=LINE, height=54)
        bar.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 10))
        bar.grid_columnconfigure(0, weight=1)
        self.entry = ctk.CTkEntry(bar, placeholder_text="Message Jarvis..." + ("  (or just talk)" if config.get("audio.microphone", True) else ""), height=44,
                                  corner_radius=22, fg_color=PANEL2, border_width=0, text_color=TEXT,
                                  placeholder_text_color=c("#69748a"), font=ctk.CTkFont(FONT, 14))
        self.entry.grid(row=0, column=0, sticky="ew", padx=(16, 6), pady=5)
        self.entry.bind("<Return>", lambda e: self._send())
        ctk.CTkButton(bar, text="➤", width=44, height=40, corner_radius=20, fg_color=ACCENT, hover_color=c("#67e8f9"),
                      text_color=c("#06202a"), font=ctk.CTkFont(FONT, 17, "bold"), command=self._send).grid(
                          row=0, column=1, padx=(0, 7), pady=6)

    def _welcome(self):
        """What the chat shows before the first message: a greeting and a few things to try."""
        self.welcome = ctk.CTkFrame(self.chat, fg_color="transparent")
        self.welcome.pack(fill="x", pady=(70, 0))
        hour = datetime.datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        ctk.CTkLabel(self.welcome, text=f"Good {part}, {config.user()}",
                     font=ctk.CTkFont(TITLE_FONT, 26), text_color=TEXT).pack()
        ctk.CTkLabel(self.welcome, text=("Say \"Jarvis\" and ask anything, or try one of these:" if config.get("audio.microphone", True) else "Ask anything, or try one of these:"),
                     font=ctk.CTkFont(FONT, 13), text_color=DIM).pack(pady=(4, 18))
        grid = ctk.CTkFrame(self.welcome, fg_color="transparent")
        grid.pack()
        for i, text in enumerate(SUGGESTIONS):
            ctk.CTkButton(grid, text=text, width=270, height=44, corner_radius=14, fg_color=PANEL2,
                          hover_color=LINE, border_width=1, border_color=LINE, text_color=TEXT,
                          font=ctk.CTkFont(FONT, 13), command=lambda t=text: events.typed.put(t)).grid(
                              row=i // 2, column=i % 2, padx=6, pady=6)

    def _build_plan(self, tab):
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(1, weight=1); tab.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(tab, text="Current task plan", font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT).grid(
            row=0, column=0, sticky="w", padx=6, pady=(4, 4))
        self.plan_box = ctk.CTkScrollableFrame(tab, fg_color=BG, corner_radius=12, height=200)
        self.plan_box.grid(row=1, column=0, sticky="nsew")
        self.plan_empty = ctk.CTkLabel(self.plan_box, text="No multi-step task running. Plans appear here as he works.",
                                       text_color=DIM)
        self.plan_empty.pack(anchor="w", padx=10, pady=10)
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=2, column=0, sticky="ew", pady=(14, 4))
        ctk.CTkLabel(top, text="Background jobs", font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT).pack(side="left", padx=6)
        ctk.CTkButton(top, text="Run workflow...", width=130, fg_color=PANEL2, hover_color=LINE,
                      command=self._run_workflow_dialog).pack(side="right", padx=4)
        self.jobs_box = ctk.CTkTextbox(tab, fg_color=BG, text_color=TEXT, font=ctk.CTkFont("Consolas", 12),
                                       corner_radius=12, state="disabled")
        self.jobs_box.grid(row=3, column=0, sticky="nsew")

    def _build_brains(self, tab):
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=4, pady=(2, 8))
        self.brains_sum = ctk.CTkLabel(top, text="", font=ctk.CTkFont(FONT, 13, "bold"), text_color=TEXT, anchor="w")
        self.brains_sum.pack(side="left", padx=4)
        ctk.CTkButton(top, text="↻  Try all again", width=130, height=30, corner_radius=10, fg_color=PANEL2,
                      hover_color=LINE, font=ctk.CTkFont(FONT, 12),
                      command=lambda: (llm.clear_rests(), self._brains_refresh())).pack(side="right", padx=4)
        self.brains_list = ctk.CTkScrollableFrame(tab, fg_color=BG, corner_radius=12,
                                                  scrollbar_button_color=LINE, scrollbar_button_hover_color=c("#33405a"))
        self.brains_list.grid(row=1, column=0, sticky="nsew")
        self.brains_list.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(tab, text="Bars show today's requests: the limit comes from the service itself (Groq, OpenRouter) "
                     "or is learned the first time a model runs out (Gemini). Jarvis skips used-up models by himself.",
                     text_color=DIM, font=ctk.CTkFont(FONT, 11), wraplength=540, justify="left", anchor="w").grid(
                         row=2, column=0, sticky="ew", padx=6, pady=(8, 0))
        self.brain_rows = {}

    @staticmethod
    def _clock(t):
        if not t:
            return ""
        left = t - time.time()
        if left < 90:
            return f"{max(1, int(left))} s"
        if left < 3600:
            return f"{int(left // 60)} min"
        return time.strftime("%H:%M", time.localtime(t))

    def _brain_row(self, model):
        r = ctk.CTkFrame(self.brains_list, fg_color=PANEL2, corner_radius=10)
        r.grid(column=0, sticky="ew", padx=6, pady=3)
        r.grid_columnconfigure(1, weight=1)
        dot = ctk.CTkLabel(r, text="●", width=18, font=ctk.CTkFont(FONT, 14))
        dot.grid(row=0, column=0, rowspan=2, padx=(12, 4), pady=8)
        name = ctk.CTkLabel(r, text="", anchor="w", text_color=TEXT, font=ctk.CTkFont(FONT, 13, "bold"))
        name.grid(row=0, column=1, sticky="w", pady=(8, 0))
        sub = ctk.CTkLabel(r, text="", anchor="w", text_color=DIM, font=ctk.CTkFont(FONT, 11))
        sub.grid(row=1, column=1, sticky="w", pady=(0, 8))
        bar = ctk.CTkProgressBar(r, width=150, height=8, corner_radius=4, fg_color=LINE)
        bar.grid(row=0, column=2, padx=12, pady=(12, 0), sticky="e")
        nums = ctk.CTkLabel(r, text="", text_color=DIM, font=ctk.CTkFont("Consolas", 11), anchor="e")
        nums.grid(row=1, column=2, padx=12, pady=(0, 8), sticky="e")
        pill = ctk.CTkLabel(r, text="", width=140, height=26, corner_radius=13, fg_color=BG,
                            font=ctk.CTkFont(FONT, 11, "bold"))
        pill.grid(row=0, column=3, rowspan=2, padx=(4, 12))
        self.brain_rows[model] = (r, dot, name, sub, bar, nums, pill)
        return self.brain_rows[model]

    def _brains_refresh(self):
        rows = llm.usage_report()
        ready = sum(1 for x in rows if x["state"] == "ready")
        self.brains_sum.configure(text=f"{ready} of {len(rows)} brains ready right now")
        seen = set()
        for i, x in enumerate(rows):
            seen.add(x["model"])
            r, dot, name, sub, bar, nums, pill = self.brain_rows.get(x["model"]) or self._brain_row(x["model"])
            r.grid(row=i)
            label, color = STATE_LOOK[x["state"]]
            if x["state"] == "busy":
                label = f"Busy · back in {self._clock(time.time() + x['wait'])}"
            elif x["state"] == "out":
                label = f"Used up · back {self._clock(x['reset_at'] or time.time() + x['wait'])}"
            dot.configure(text_color=color)
            pill.configure(text=label, text_color=color)
            short = x["name"].split("/")[-1].replace(":free", "")
            name.configure(text=short if len(short) <= 26 else short[:25] + "…")
            sub.configure(text=f"{x['provider'].capitalize()}  ·  {' + '.join(x['tiers'])} brain"
                               + (f"  ·  {x['seconds']:.1f} s" if x.get("seconds") else "") + (f"  ·  {x['failed']:.0%} failed" if x.get("answers", 0) >= 4 and x["failed"] >= .1 else "")
                               + (f"  ·  {x['why']}" if x["why"] and x["state"] != "out" else ""))
            lim, left, used = x["limit"], x["left"], x["used"]
            if lim:
                left = lim - used if left is None else left
                bar.set(max(0.0, min(1.0, left / lim)))
                bar.configure(progress_color=GOOD if left / lim > 0.3 else WARN if left > 0 else BAD)
                nums.configure(text=f"{left} of {lim} left today")
            else:
                bar.set(0 if x["state"] == "out" else 1)
                bar.configure(progress_color=BAD if x["state"] == "out" else c("#2f3a4f"))
                nums.configure(text=f"used {used} today · limit unknown")
        for m in list(self.brain_rows):
            if m not in seen:
                self.brain_rows.pop(m)[0].destroy()

    def _build_activity(self, tab):
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(0, weight=1)
        self.activity = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont("Consolas", 12), fg_color=BG,
                                       text_color=TEXT, corner_radius=12, state="disabled")
        self.activity.grid(row=0, column=0, sticky="nsew")
        for tag, color in (("ok", GOOD), ("fail", BAD), ("ask", WARN), ("req", ACCENT)):
            self.activity._textbox.tag_configure(tag, foreground=color)

    def _build_memory(self, tab):
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8)); top.grid_columnconfigure(0, weight=1)
        self.mem_entry = ctk.CTkEntry(top, placeholder_text="Add a fact for Jarvis to remember...", height=38,
                                      fg_color=PANEL2, border_color=LINE)
        self.mem_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkButton(top, text="Add", width=70, fg_color=ACCENT2, text_color=BG, hover_color=ACCENT,
                      command=self._mem_add).grid(row=0, column=1, padx=(0, 8))
        ctk.CTkButton(top, text="Refresh", width=80, fg_color=PANEL2, hover_color=LINE,
                      command=self._mem_refresh).grid(row=0, column=2)
        self.mem_list = ctk.CTkScrollableFrame(tab, fg_color=BG, corner_radius=12)
        self.mem_list.grid(row=1, column=0, sticky="nsew"); self.mem_list.grid_columnconfigure(0, weight=1)
        self.mem_note = ctk.CTkLabel(tab, text="", text_color=WARN)
        self.mem_note.grid(row=2, column=0, sticky="w")

    def _build_tools(self, tab):
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(1, weight=1); tab.grid_rowconfigure(3, weight=2)
        ctk.CTkLabel(tab, text="Plugins and MCP servers", font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT).grid(
            row=0, column=0, sticky="w", padx=6, pady=(4, 4))
        self.plugin_list = ctk.CTkScrollableFrame(tab, fg_color=BG, corner_radius=12, height=170)
        self.plugin_list.grid(row=1, column=0, sticky="nsew"); self.plugin_list.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=2, column=0, sticky="ew", pady=(12, 4))
        ctk.CTkLabel(top, text="All tools", font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT).pack(side="left", padx=6)
        ctk.CTkButton(top, text="Refresh", width=90, fg_color=PANEL2, hover_color=LINE,
                      command=self._tools_refresh).pack(side="right")
        self.tools_box = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont("Consolas", 12), fg_color=BG,
                                        text_color=TEXT, corner_radius=12, state="disabled")
        self.tools_box.grid(row=3, column=0, sticky="nsew")

    def _build_settings(self, tab):
        from ui.settings_page import SettingsPage
        self.settings_page = SettingsPage(self, tab)

    def _voice_status(self):
        from core import voiceprint
        st = voiceprint.status()
        p, n = st["recordings"]
        if not st["trained"]:
            return f"Not trained ({p} + {n} recordings)" if p or n else "Not trained"
        r = st["report"]
        return (f"Trained {r.get('made', '')}: heard {r.get('heard', 0):.0%} of your 'Hey Jarvis' in its test · "
                f"{'ONLY your voice' if st['on'] else 'in use, other people are heard too'}")

    def _delete_voice(self):
        from tkinter import messagebox
        from core import voiceprint, wakeword
        if messagebox.askyesno("Delete voice recordings", "Delete all your 'Hey Jarvis' recordings and the personal "
                               "wake word model? Jarvis goes back to the normal wake word."):
            voiceprint.delete_all()
            wakeword.unload()
            self.voice_note.configure(text=self._voice_status())

    # ---------------------------------------------------------------- chat helpers
    def _bubble(self, who, text):
        if getattr(self, "welcome", None) is not None:
            try:
                self.welcome.destroy()
            except tk.TclError:
                pass
            self.welcome = None
        row = ctk.CTkFrame(self.chat, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=5)
        stamp = datetime.datetime.now().strftime("%H:%M")
        if who == "info":
            ctk.CTkLabel(row, text=text, text_color=c("#6b7487"), font=ctk.CTkFont(FONT, 11), wraplength=620,
                         justify="center", fg_color=PANEL2, corner_radius=10).pack(anchor="center", ipadx=10, ipady=2)
            self._last_jarvis = None
        elif who == "you":
            box = ctk.CTkFrame(row, fg_color=USER_BUBBLE, corner_radius=18)
            box.pack(anchor="e", padx=(120, 0))
            ctk.CTkLabel(box, text=text, wraplength=520, justify="left", text_color=c("#f2f4ff"),
                         font=ctk.CTkFont(FONT, 14), anchor="w").pack(anchor="w", padx=16, pady=(9, 0))
            ctk.CTkLabel(box, text=stamp, text_color=c("#a9adf0"), font=ctk.CTkFont(FONT, 9)).pack(
                anchor="e", padx=12, pady=(0, 5))
            self._last_jarvis = None
        else:
            line = ctk.CTkFrame(row, fg_color="transparent")
            line.pack(anchor="w", padx=(0, 120))
            ctk.CTkLabel(line, text="J", width=30, height=30, corner_radius=15, fg_color=ACCENT2, text_color=c("#e6fbff"),
                         font=ctk.CTkFont(TITLE_FONT, 13)).pack(side="left", anchor="n", padx=(0, 10), pady=2)
            box = ctk.CTkFrame(line, fg_color=PANEL2, corner_radius=18, border_width=1, border_color=LINE)
            box.pack(side="left")
            ctk.CTkLabel(box, text="Jarvis  ·  " + stamp, text_color=ACCENT, font=ctk.CTkFont(FONT, 10, "bold")).pack(
                anchor="w", padx=16, pady=(8, 0))
            label = ctk.CTkLabel(box, text=text, wraplength=520, justify="left", text_color=TEXT,
                                 font=ctk.CTkFont(FONT, 14), anchor="w")
            label.pack(anchor="w", padx=16, pady=(0, 4 if self._question else 10))
            self._last_jarvis = label
            if self._question:
                self._answer_buttons(box, label, self._question)
        rows = self.chat.winfo_children()
        if len(rows) > 150:
            rows[0].destroy()
        self.after(60, self._scroll_chat)

    def _answer_buttons(self, box, label, question):
        """Under an answer to him: copy it, hear it again, or have a different, stronger brain answer again."""
        bar = ctk.CTkFrame(box, fg_color="transparent")
        bar.pack(anchor="w", padx=10, pady=(0, 6))

        def copy():
            self.clipboard_clear(); self.clipboard_append(answer_text(label.cget("text")))
            buttons[0].configure(text="Copied ✓")
            self.after(1500, lambda: buttons[0].winfo_exists() and buttons[0].configure(text="Copy"))

        def again():
            text = answer_text(label.cget("text"))
            threading.Thread(target=lambda: voice.say(text, wait=False, show=False), daemon=True).start()

        def better():
            buttons[2].configure(state="disabled", text="Asking a stronger brain...")
            brain.ask_better(question)
        buttons = []
        for text, act in (("Copy", copy), ("Say again", again), ("✦ Better answer", better)):
            b = ctk.CTkButton(bar, text=text, width=10, height=22, corner_radius=8, fg_color="transparent", hover_color=LINE,
                              text_color=ACCENT if act is better else DIM, font=ctk.CTkFont(FONT, 11), command=act)
            b.pack(side="left", padx=2)
            buttons.append(b)

    def _jarvis_says(self, text):
        """Sentences of one answer go into one bubble."""
        if self._last_jarvis is not None:
            try:
                self._last_jarvis.configure(text=self._last_jarvis.cget("text") + " " + text)
                self.after(60, self._scroll_chat)
                return
            except tk.TclError:
                pass
        self._bubble("jarvis", text)

    def _scroll_chat(self):
        try:
            self.chat._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def _log(self, text, tag=None):
        self.activity.configure(state="normal")
        self.activity.insert("end", f"{datetime.datetime.now():%H:%M:%S}  {text}\n", tag)
        self.activity.see("end")
        self.activity.configure(state="disabled")

    # ---------------------------------------------------------------- state and animation
    def _shown_state(self):
        if not voice.microphone_open and self.state_name == "listening":
            return "ready"                               # nothing hears him: typing only
        return "muted" if voice.muted and self.state_name in ("listening", "starting") else self.state_name

    def _set_state(self, name):
        self.state_name = name
        shown = self._shown_state()
        self.status.configure(text=shown.capitalize())
        try:
            self.state_pill.configure(text="●  " + shown.capitalize(), text_color=COLORS.get(shown, DIM))
        except Exception:
            pass

    def _animate(self):
        shown = self._shown_state()
        speed, amp = PULSE.get(shown, (0.05, 2))
        if config.get("ui.calm", False):
            speed, amp = speed * 0.35, amp * 0.4
        self.phase += speed
        grow = amp * (0.5 + 0.5 * math.sin(self.phase))
        color = COLORS.get(shown, DIM)
        spin = {"thinking": 6, "speaking": 3, "listening": 0.8}.get(shown, 0.3)
        self.reactor.draw(color, grow, spin)
        try:
            self.orb.reactor.draw(color, grow * 0.6, spin)
        except tk.TclError:
            pass
        self.after(50, self._animate)

    def _refresh_side(self):
        try:
            st = llm.status()
            for tier in ("fast", "smart"):
                models = st[tier]
                ready = sum(1 for m, ok, _ in models if ok)
                share = ready / len(models) if models else 0
                bar, num = self.tier_bars[tier]
                bar.set(share)
                bar.configure(progress_color=GOOD if share > 0.4 else WARN if ready else BAD)
                num.configure(text=f"{ready}/{len(models)}")
            if self.tabs.get() == "Brains":
                self._brains_refresh()
            self._jobs_refresh()
        except Exception:
            pass
        self.after(3000, self._refresh_side)

    # ---------------------------------------------------------------- tray
    def _start_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except Exception as e:
            print("   [tray icon unavailable]", e)
            return
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((2, 2, 62, 62), fill=(7, 11, 17, 255), outline=(56, 189, 248, 255), width=4)
        d.ellipse((22, 22, 42, 42), fill=(56, 189, 248, 255))
        ui = lambda f: (lambda icon, item: self.q.put(("ui_call", {"f": f})))
        menu = pystray.Menu(
            pystray.MenuItem("Show / hide Jarvis", ui(self.toggle_window), default=True),
            pystray.MenuItem("Show / hide orb", ui(self._toggle_orb)),
            pystray.MenuItem("Mute / unmute microphone", ui(self._toggle_mic)),
            pystray.MenuItem("STOP current task", ui(self._stop)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Jarvis", ui(self.quit_app)))
        self.tray = pystray.Icon("jarvis", img, "Jarvis", menu)
        try:
            self.tray.run_detached()
        except Exception as e:
            print("   [tray icon failed]", e)
            self.tray = None

    def _toggle_orb(self):
        if self.orb.state() == "withdrawn":
            self.orb.deiconify()
        else:
            self.orb.withdraw()

    # ---------------------------------------------------------------- buttons
    def toggle_window(self):
        if self.hidden:
            self.deiconify(); self.lift(); self.focus_force()
        else:
            self.withdraw()
        self.hidden = not self.hidden

    def _window_command(self, action, page=""):
        """For the jarvis_window tool (called from the brain's thread): show / hide the window or open a page.
        Runs on the window's thread and waits for it, so the answer says what really happened."""
        import threading
        done, out = threading.Event(), {}

        def run():
            try:
                if action == "hide":
                    if not self.hidden:
                        self.withdraw(); self.hidden = True
                    out["r"] = "The Jarvis window is hidden (the orb and the tray icon stay)."
                    return
                if self.hidden or self.state() in ("withdrawn", "iconic"):
                    self.deiconify(); self.hidden = False
                self.lift(); self.focus_force()
                if action == "page" and page:
                    names = {n.lower(): n for n, _ in NAV}
                    want = page.strip().lower()
                    hit = names.get(want) or next((n for k, n in names.items() if want in k or k in want), None)
                    if not hit:
                        out["r"] = f"There is no page called '{page}'. Pages: {', '.join(n for n, _ in NAV)}."
                        return
                    self._go(hit)
                    out["r"] = f"The {hit} page is open now (checked: {self.tabs.get()} is showing)."
                    return
                out["r"] = f"The Jarvis window is shown, on the {self.tabs.get()} page."
            except Exception as e:
                out["r"] = f"Error: {e}"
            finally:
                done.set()
        self.after(0, run)
        return out.get("r") if done.wait(5) else "Error: the window did not answer (it may be busy)."

    def quit_app(self):
        try:
            moods.goodbye()                          # Night mood dimmed the screen: it gets its own brightness back
        except Exception:
            pass
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        os._exit(0)

    def _send(self):
        text = self.entry.get().strip()
        if text:
            self.entry.delete(0, "end")
            events.typed.put(text)

    def _stop(self):
        voice.request_stop("STOP button")
        permissions.gui_answer(False)
        self.task.configure(text="Stopped.")

    def _prayer_tick(self):
        text = self.prayer_page.tick() if self.prayer_page else ""
        self.prayer_lbl.configure(text=("🕌  " + text) if text else "")
        if self.tabs.get() == "Prayer" and int(time.time()) % 30 == 0:
            self.prayer_page.refresh()
        if self.tabs.get() == "Football":
            self.football_page.tick()
        if self.tabs.get() == "Life" and int(time.time()) % 20 == 0:     # picks up what he told Jarvis
            self.life_page.refresh()
        self.after(1000, self._prayer_tick)

    def _background_flip(self):
        self.bg_switch.toggle()

    def _toggle_background(self):
        from core import background
        background.set_paused(not bool(self.bg_switch.get()), "the window switch")

    def _show_background(self, paused):
        if paused:
            self.bg_switch.deselect(); self.bg_switch.configure(text=t("Background paused"), text_color=WARN)
        else:
            self.bg_switch.select(); self.bg_switch.configure(text=t("Background on"), text_color=DIM)

    def _mood_menu(self):
        menu = tk.Menu(self, tearoff=0, bg=PANEL, fg=TEXT, activebackground=PANEL2, activeforeground=TEXT)
        for m in moods.MOODS.values():
            menu.add_command(label=f"{'✓' if m.key == moods.active().key else '   '} {m.icon}  {m.name}   –   {m.about}",
                             command=lambda k=m.name.lower(): events.typed.put(f"{k} mood"))
        b = self.mood_btn
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 4)

    def _show_mood(self, data):
        """The mood button, and for Night mood a calmer, dimmer window."""
        m = moods.MOODS[data["key"]]
        on = m.key != "normal"
        self.mood_btn.configure(text=f"{m.icon}  {m.name}" + (" …" if data.get("working") else ""),
                                fg_color=USER_BUBBLE if on else PANEL2, text_color="#ffffff" if on else DIM)
        calm = bool(config.get("ui.calm", False))
        self.attributes("-alpha", 0.95 if calm else 1.0)
        if getattr(self, "orb", None):
            self.orb.attributes("-alpha", 0.45 if calm else 1.0)
        if getattr(self, "settings_page", None):
            self.settings_page.load()

    def _toggle_mic(self):
        from core import privacy
        privacy.set_mic(voice.muted, "the window")
        self._show_mic()

    def _show_mic(self):
        self.mic_btn.configure(text="⌨  No mic" if not voice.microphone_open else "🔇  Mic off" if voice.muted else "🎙  Mic on",
                               fg_color=c("#5b1d24") if voice.muted else PANEL2)
        self._set_state(self.state_name)

    def _set_brain(self, choice):
        brain.mode = "auto"
        if True:
            config.CFG.setdefault("router", {})["default_tier"] = "smart" if choice == "Smart" else "fast"
        self._log(f"Brain set to {choice}")

    def _run_workflow_dialog(self):
        from core import jobs
        names = list(jobs.load_workflows())
        name = ctk.CTkInputDialog(text="Workflow to run:\n" + (", ".join(names) or "(none saved yet)"),
                                  title="Run workflow").get_input()
        if name:
            events.typed.put(f"run the workflow {name}")

    # ---------------------------------------------------------------- memory
    def _mem_add(self):
        text = self.mem_entry.get().strip()
        if not text:
            return
        try:
            memory.add_fact(text); self.mem_entry.delete(0, "end"); self.mem_note.configure(text="")
        except Exception as e:
            self.mem_note.configure(text=str(e))
        self._mem_refresh()

    def _mem_edit(self, fact):
        new = ctk.CTkInputDialog(text=f"Edit memory #{fact['id']}:\n{fact['text']}", title="Edit memory").get_input()
        if new and new.strip():
            try:
                memory.update_fact(fact["id"], new.strip()); self.mem_note.configure(text="")
            except Exception as e:
                self.mem_note.configure(text=str(e))
            self._mem_refresh()

    def _mem_delete(self, fact):
        memory.delete_fact(fact["id"]); self._mem_refresh()

    def _mem_refresh(self):
        for w in self.mem_list.winfo_children():
            w.destroy()
        try:
            facts = memory.list_facts(200)
        except Exception:
            facts = []
        if not facts:
            ctk.CTkLabel(self.mem_list, text="Nothing saved yet. Say 'remember that...' or add a fact above.",
                         text_color=DIM).grid(row=0, column=0, sticky="w", padx=10, pady=10)
        for row, fact in enumerate(facts):
            stars = "★" * int(fact.get("importance") or 2)
            ctk.CTkLabel(self.mem_list, text=f"#{fact['id']}  [{fact.get('category') or 'other'} {stars}]   {fact['text']}",
                         anchor="w", justify="left", wraplength=560,
                         text_color=TEXT).grid(row=row, column=0, sticky="w", padx=10, pady=5)
            ctk.CTkButton(self.mem_list, text="Edit", width=60, fg_color=PANEL2, hover_color=LINE,
                          command=lambda f=fact: self._mem_edit(f)).grid(row=row, column=1, padx=4)
            ctk.CTkButton(self.mem_list, text="Delete", width=64, fg_color=c("#7f1d1d"), hover_color=BAD,
                          command=lambda f=fact: self._mem_delete(f)).grid(row=row, column=2, padx=4)

    # ---------------------------------------------------------------- tools and plugins
    def _tools_refresh(self):
        groups = {}
        for t in registry.TOOLS.values():
            groups.setdefault(t.source if t.source != "builtin" else t.func.__module__, []).append(t)
        lines = [f"{len(registry.TOOLS)} tools.  SAFE runs at once, CONFIRM asks you, DANGEROUS needs 'yes confirm'.\n"]
        for module in sorted(groups):
            lines.append(f"\n{module}")
            for t in sorted(groups[module], key=lambda t: t.name):
                lines.append(f"   [{registry.risk_of(t):<9}] {t.name} - {t.description[:110]}")
        self.tools_box.configure(state="normal")
        self.tools_box.delete("1.0", "end")
        self.tools_box.insert("end", "\n".join(lines))
        self.tools_box.configure(state="disabled")
        self._plugins_refresh()

    def _plugins_refresh(self):
        for w in self.plugin_list.winfo_children():
            w.destroy()
        from tools import freefall_tool
        ctk.CTkLabel(self.plugin_list, text="Freefall  (built in)\nScreen jobs of several steps: he looks, clicks and types by himself until it is done. "
                     "On: used automatically. Off: never used. You can also say 'turn Freefall off'.", anchor="w", justify="left",
                     text_color=TEXT, wraplength=620).grid(row=0, column=0, sticky="w", padx=10, pady=6)
        self.freefall_switch = ctk.CTkSwitch(self.plugin_list, text="", progress_color=ACCENT2, command=self._freefall_toggle)
        if freefall_tool.enabled():
            self.freefall_switch.select()
        self.freefall_switch.grid(row=0, column=1, padx=10)
        row = 1
        try:
            from core import plugins
            plugins.scan()
            for key, e in plugins.info.items():
                desc = f"{e.get('name')}  v{e.get('version', '')}\n{e.get('description', '')}"
                if e.get("tools"):
                    desc += f"\nTools: {', '.join(e['tools'])}"
                if e.get("changed"):
                    desc += "\nCHANGED since you approved it: check the code before enabling again."
                if e.get("error"):
                    desc += f"\nError: {e['error']}"
                ctk.CTkLabel(self.plugin_list, text=desc, anchor="w", justify="left", text_color=TEXT,
                             wraplength=620).grid(row=row, column=0, sticky="w", padx=10, pady=6)
                sw = ctk.CTkSwitch(self.plugin_list, text="", progress_color=ACCENT2,
                                   command=lambda k=key: self._plugin_toggle(k))
                if e.get("enabled"):
                    sw.select()
                sw.grid(row=row, column=1, padx=10)
                row += 1
        except Exception as ex:
            ctk.CTkLabel(self.plugin_list, text=f"Plugins: {ex}", text_color=BAD).grid(row=row, column=0, sticky="w")
            row += 1
        try:
            from core import mcp_client
            for s in mcp_client.summary():
                tools = ", ".join(f"{n} [{r}]" for n, r in s["tools"][:12])
                ctk.CTkLabel(self.plugin_list, text=f"MCP server {s['name']}: {s['status']}" + (f": {s['error'].replace('he has to', 'you have to').replace('wants him', 'wants you')}" if s["error"] else "") + f"\n{tools}",
                             anchor="w", justify="left", text_color=TEXT, wraplength=620).grid(
                                 row=row, column=0, sticky="w", padx=10, pady=6)
                bar = ctk.CTkFrame(self.plugin_list, fg_color="transparent")
                bar.grid(row=row, column=1, padx=10, sticky="e")
                buttons = [("Test", "test"), ("Permissions", "permissions")] + ([("Log out", "logout") if s["status"] == "running" else ("Log in", "login")] if s["login"] else [])
                for n, (label, what) in enumerate(buttons):
                    ctk.CTkButton(bar, text=label, width=92, fg_color=PANEL2, hover_color=LINE, text_color=TEXT,
                                  command=lambda name=s["name"], w=what: self._mcp_do(name, w)).grid(row=n, column=0, pady=2)
                row += 1
        except Exception:
            pass
        if row == 1:
            ctk.CTkLabel(self.plugin_list, text="No plugins yet. Put a folder with plugin.yaml in plugins\\, or add MCP "
                         "servers in config.yaml.", text_color=DIM).grid(row=1, column=0, sticky="w", padx=10, pady=10)

    def _mcp_do(self, name, what):
        """The buttons of an MCP server. Slow things run beside the window."""
        from core import mcp_client, mcp_login
        if what == "permissions":
            return self._mcp_permissions(name)

        def work():
            try:
                if what == "login":
                    s = mcp_client.log_in(name)
                    text, kind = (f"MCP {name}: logged in, {len(s.tools)} tools", "ask") if s.status == "running" else (f"MCP {name}: {s.error or s.status}", "fail")
                elif what == "logout":
                    text, kind = f"MCP {name}: logged out" + ("" if mcp_client.log_out(name) else " here (the service did not confirm it)"), "ask"
                else:
                    steps = mcp_client.test(name)
                    text = f"MCP {name}: " + "; ".join(f"{a}: {'ok' if ok else 'PROBLEM'}, {d}" for a, ok, d in steps)
                    kind = "ask" if all(ok for _, ok, _ in steps) else "fail"
            except (LookupError, ValueError, mcp_client.SetupError) as ex:
                text, kind = f"MCP {name}: {ex}", "fail"
            except Exception as ex:
                text, kind = f"MCP {name}: {mcp_login.explain(ex)}", "fail"
            self.after(0, lambda: (self._log(text, kind), self._plugins_refresh()))
        self._log({"login": f"MCP {name}: the login page opens in your browser (5 minutes)", "logout": f"MCP {name}: logging out...", "test": f"MCP {name}: testing..."}[what], "ask")
        threading.Thread(target=work, daemon=True).start()

    def _mcp_permissions(self, name):
        from core import mcp_client
        s = mcp_client.find(name)
        words = {"Off": "off", "Strong yes": "strong", "Ask": "ask", "Without asking": "allow"}
        shown = {"OFF": "Off", "DANGEROUS": "Strong yes", "CONFIRM": "Ask", "SAFE": "Without asking"}
        win = ctk.CTkToplevel(self)
        win.title(f"What {name} may do")
        win.geometry("620x460")
        win.after(200, win.lift)
        box = ctk.CTkScrollableFrame(win, fg_color=PANEL)
        box.pack(fill="both", expand=True, padx=10, pady=10)
        box.grid_columnconfigure(0, weight=1)

        def set_(tool, label):
            try:
                mcp_client.permit(name, words[label], tool)
                self._log(f"MCP {name}{' ' + tool if tool else ''}: {label}", "ask")
            except Exception as ex:
                self._log(f"MCP {name}: not saved, {ex}", "fail")
            self._plugins_refresh()
        ctk.CTkLabel(box, text="The whole server", text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        m = ctk.CTkOptionMenu(box, values=["Off", "Strong yes", "Ask"], command=lambda v: set_("", v))
        m.set("choose")
        m.grid(row=0, column=1, padx=8)
        levels = dict(s.tools)
        for i, t in enumerate(s._raw, 1):
            jname = next((n for n in levels if n.endswith("_" + re.sub(r"[^a-zA-Z0-9_]+", "_", t.name)[:40])), None)
            ctk.CTkLabel(box, text=f"{t.name}\n{(t.description or '')[:110]}", text_color=TEXT, anchor="w", justify="left", wraplength=400).grid(row=i, column=0, sticky="w", padx=8, pady=4)
            m = ctk.CTkOptionMenu(box, values=list(words), command=lambda v, n=t.name: set_(n, v))
            m.set(shown.get(levels.get(jname), "Ask"))
            m.grid(row=i, column=1, padx=8)
        if not s._raw:
            ctk.CTkLabel(box, text="Its tools are shown when it is connected.", text_color=DIM).grid(row=1, column=0, sticky="w", padx=8)

    def _freefall_toggle(self):
        from tools import freefall_tool
        try:
            freefall_tool.switch(bool(self.freefall_switch.get()))
            self._log(f"Freefall {'on' if freefall_tool.enabled() else 'off'}", "ask")
        except Exception as ex:
            self._log(f"Freefall: not saved, {ex}", "fail")
            self._plugins_refresh()

    def _plugin_toggle(self, key):
        from core import plugins
        e = plugins.info.get(key, {})
        if e.get("enabled"):
            self._plugin_set(key, False)
            return
        # turning a plugin on runs its code: show exactly what will run, and enable only on an explicit click
        folder = os.path.join(ROOT, "plugins", key)
        code = []
        for fn in sorted(os.listdir(folder)):
            if fn.endswith((".py", ".yaml", ".yml")):
                with open(os.path.join(folder, fn), encoding="utf-8", errors="replace") as f:
                    code.append(f"# ===== {fn} =====\n{f.read()}")
        win = ctk.CTkToplevel(self)
        win.title(f"Enable plugin {e.get('name', key)}?")
        win.geometry("820x560")
        win.configure(fg_color=BG)
        win.attributes("-topmost", True)
        ctk.CTkLabel(win, text=f"DANGEROUS: enabling '{e.get('name', key)}' lets Jarvis run this code on your PC. "
                     "Read it first.", text_color=WARN, font=ctk.CTkFont(FONT, 14, "bold"), wraplength=780).pack(padx=16, pady=(14, 6), anchor="w")
        box = ctk.CTkTextbox(win, fg_color=c("#0b0f15"), text_color=c("#d1d5db"), font=ctk.CTkFont("Consolas", 12), wrap="none")
        box.insert("end", "\n\n".join(code))
        box.configure(state="disabled")
        box.pack(fill="both", expand=True, padx=16, pady=6)
        row = ctk.CTkFrame(win, fg_color="transparent"); row.pack(pady=(4, 14))

        def done(ok):
            win.destroy()
            if ok:
                self._plugin_set(key, True)
            else:
                self._tools_refresh()
        ctk.CTkButton(row, text="Enable plugin", fg_color=c("#b45309"), hover_color=WARN,
                      command=lambda: done(True)).pack(side="left", padx=6)
        ctk.CTkButton(row, text="Cancel", fg_color=PANEL2, hover_color=LINE, command=lambda: done(False)).pack(side="left", padx=6)
        win.protocol("WM_DELETE_WINDOW", lambda: done(False))

    def _plugin_set(self, key, on):
        from core import plugins
        from core.logger import log_action
        try:
            plugins.set_enabled(key, on)
            log_action("APPROVED" if on else "PLUGIN", f"plugin {key} {'enabled' if on else 'disabled'} from the GUI")
            self._log(f"Plugin {key} {'enabled' if on else 'disabled'}", "ask")
        except Exception as ex:
            self._log(f"Plugin {key}: {ex}", "fail")
        self._tools_refresh()

    def _jobs_refresh(self):
        from core import jobs
        items = jobs.list_jobs()
        text = "\n".join(f"#{j['id']:<3} {j['status']:<9} {j['started']}  {j['seconds']:>4}s  {j['name'][:40]:<40} "
                         f"{(j['result'] or j['last'])[:90]}" for j in reversed(items)) or \
            "No background jobs. Say 'do X in the background', or run a saved workflow."
        try:
            rem = jobs.list_reminders()
            if rem:
                text += "\n\nReminders:\n" + "\n".join(f"  {r['at'][:16]}  {r['text']}" for r in rem)
            wfs = jobs.load_workflows()
            if wfs:
                text += "\n\nSaved workflows:\n" + "\n".join(
                    f"  {w['name']:<16} {w.get('schedule') or 'manual':<18} {'on' if w.get('enabled', True) else 'off':<4}"
                    f"{w.get('description', '')[:60]}" for w in wfs.values())
        except Exception:
            pass
        self.jobs_box.configure(state="normal")
        self.jobs_box.delete("1.0", "end")
        self.jobs_box.insert("end", text)
        self.jobs_box.configure(state="disabled")

    def _show_plan(self, plan, request=""):
        for w in self.plan_box.winfo_children():
            w.destroy()
        if not plan:
            ctk.CTkLabel(self.plan_box, text=f"Working on: {request}" if request else "No plan yet.",
                         text_color=DIM).pack(anchor="w", padx=10, pady=10)
            return
        if request:
            ctk.CTkLabel(self.plan_box, text=request, text_color=ACCENT, font=ctk.CTkFont(FONT, 13, "bold"),
                         wraplength=700, justify="left").pack(anchor="w", padx=10, pady=(8, 4))
        for i, s in enumerate(plan, 1):
            st = s.get("status", "todo")
            color = {"done": GOOD, "failed": BAD, "doing": WARN}.get(st, DIM)
            ctk.CTkLabel(self.plan_box, text=f"{STATUS_ICON.get(st, '○')}  {i}. {s.get('step', '')}", text_color=color,
                         font=ctk.CTkFont(FONT, 13), anchor="w", justify="left", wraplength=700).pack(anchor="w", padx=14, pady=2)

    # ---------------------------------------------------------------- events from the assistant
    def _run_assistant(self, start_assistant):
        try:
            start_assistant()
            self.q.put(("quit", {}))
        except Exception:
            self.q.put(("error", {"text": traceback.format_exc()}))

    def _hide_for_screen_task(self):
        """A screen task in another app: the big window steps aside (the orb stays) so clicks reach that app."""
        if not self.hidden:
            self.toggle_window()

    def _remote_click(self, sx, sy, right=False, double=False):
        """Jarvis clicking his own window (Windows blocks simulated mouse input on this PC): the click is made
        inside the app, on the widget under that screen point. Called from another thread."""
        import threading
        done, result = threading.Event(), []

        def run():
            try:
                w = self.winfo_containing(int(sx), int(sy))
                if w is None:
                    result.append(False); return
                x, y = int(sx) - w.winfo_rootx(), int(sy) - w.winfo_rooty()
                b = 3 if right else 1
                w.event_generate("<Enter>", x=x, y=y)
                w.event_generate("<Motion>", x=x, y=y)
                for _ in range(2 if double else 1):
                    w.event_generate(f"<ButtonPress-{b}>", x=x, y=y)
                    w.event_generate(f"<ButtonRelease-{b}>", x=x, y=y)
                result.append(True)
            except Exception as e:
                print("   [own-window click failed]", e)
                result.append(False)
            finally:
                done.set()
        self.after(0, run)
        done.wait(2)
        return bool(result and result[0])

    def _poll(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                try:
                    self._handle(kind, data)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _handle(self, kind, data):
        if kind == "ui_call":
            data["f"]()
        elif kind == "football":
            if self.tabs.get() == "Football" and getattr(self, "football_page", None):
                self.football_page.refresh()
        elif kind == "mood":
            self._show_mood(data)
            if not data.get("working"):
                self._log(f"MOOD     {data.get('name')}" + ("" if data.get("ok", True) else "  (not everything worked)"),
                          "ok" if data.get("ok", True) else "fail")
        elif kind == "mic":                       # changed by the phone, the hotkey or the lock rule
            self._show_mic()
        elif kind == "wake_trainer":
            if self.hidden:
                self.toggle_window()
            pages.WakeTrainer(self)
        elif kind == "life":                      # changed from the phone (or by voice): show it at once
            if getattr(self, "life_page", None):
                self.life_page.refresh()
        elif kind == "toast":
            try:
                if getattr(self, "tray", None):
                    self.tray.notify(data.get("text", ""), data.get("title", "Jarvis"))   # shows even when hidden
            except Exception:
                pass
            if getattr(self, "prayer_page", None):
                self.prayer_page.refresh()
        elif kind == "background":
            self._show_background(bool(data.get("paused")))
        elif kind == "state":
            self._set_state(data.get("value", "listening"))
        elif kind == "ready":
            if self.state_name == "starting":
                self._set_state("listening")
            self._mem_refresh(); self._tools_refresh()
            self._bubble("info", "Jarvis is ready. Talk, or type below.")
        elif kind == "heard":
            self._question = brain.original_question(data.get("text", ""))
            self._bubble("you", "✦ Give me a better answer" if self._question != data.get("text", "") else self._question)
            self.task.configure(text="Working on: " + data.get("text", "")[:80])
            self._log(f"REQUEST  {data.get('text', '')}", "req")
        elif kind == "said":
            self._jarvis_says(data.get("text", ""))
        elif kind == "model":
            self.model_label.configure(fg_color=PANEL2, text=f"{data.get('tier')} brain · {data.get('model', '').split(':', 1)[-1]}")
        elif kind == "step":
            base = self.task.cget("text").split("  (step")[0]
            self.task.configure(text=base + f"  (step {data.get('n')})")
        elif kind == "tool_start":
            self._log(f"TOOL     {data.get('name')} {data.get('args', '')[:120]}")
        elif kind == "tool":
            self._log(f"{'RESULT' if data.get('ok', True) else 'FAILED'}   {data.get('name')} -> {data.get('result', '')[:220]}",
                      "ok" if data.get("ok", True) else "fail")
        elif kind == "agent":
            self._log(f"TEAM     {data.get('name')} {data.get('status')}: {data.get('goal', '')[:120]}", {"done": "ok", "failed": "fail"}.get(data.get("status"), None))
        elif kind == "plan":
            self._show_plan(data.get("plan") or [], data.get("request", ""))
        elif kind == "permission":
            g = data.get("groups") or []
            self.perm_label.configure(fg_color=c("#2a2210") if g else "transparent",
                                      text=("  🖱 Mouse & keyboard allowed  " if "screen" in g else
                                            ("Allowed: " + ", ".join(g) if g else "")))
            if not g:
                self._log(f"PERMISSION ENDED ({data.get('reason')})", "ask")
        elif kind == "plan_done":
            pass
        elif kind == "job":
            self._log(f"JOB #{data.get('id')} {data.get('line', '')}")
        elif kind == "task_done":
            secs = f" in {data.get('seconds')}s" if data.get("seconds") else ""
            if self.state_name == "thinking" and not voice._speaking.is_set():
                self._set_state("listening")
            self.task.configure(text="Stopped." if data.get("stopped") else (f"Done{secs}." if not data.get("ignored") else ""))
            self._mem_refresh()
        elif kind == "stopped":
            self._set_state("listening")
            self._log(f"STOPPED  ({data.get('reason')})", "fail")
        elif kind == "approval":
            self._question_number = data.get("number")
            if self.hidden:
                self.toggle_window()
            danger = data.get("risk") == "DANGEROUS"
            self.approval.configure(fg_color=c("#3b0d0d") if danger else c("#3a2a05"), border_color=BAD if danger else WARN)
            self.approval_title.configure(text=f"{data.get('risk')}:  {data.get('summary')}")
            self.approval_hint.configure(text=data.get("hint", "") + ("   (background job)" if data.get("background") else ""))
            details = data.get("details") or ""
            if details:
                self.approval_details.configure(state="normal")
                self.approval_details.delete("1.0", "end")
                self.approval_details.insert("end", details)
                self.approval_details.configure(state="disabled")
                self.approval_details.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 12))
            else:
                self.approval_details.grid_remove()
            self.approval.grid(row=1, column=1, sticky="ew", padx=(22, 18), pady=(10, 0))
            self._log(f"ASKING   {data.get('risk')} {data.get('tool')}: {data.get('summary')}", "ask")
        elif kind == "approval_done":
            self.approval.grid_remove()
            self._log("APPROVED" if data.get("approved") else "DENIED", "ok" if data.get("approved") else "fail")
        elif kind == "error":
            if self.hidden:
                self.toggle_window()
            self._bubble("info", "Jarvis crashed:\n" + data.get("text", ""))
            self.status.configure(text="Crashed")
        elif kind == "quit":
            self.quit_app()


def launch(start_assistant):
    App(start_assistant).mainloop()
