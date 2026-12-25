"""Quick search (Ctrl+K): type a few letters to open a page, find a setting, run an action, or ask Jarvis."""
import tkinter as tk
import customtkinter as ctk
from core import config, events, moods
from ui import theme
from ui.settings_page import SECTIONS
P = theme.P

ASK = [("🎮  Make me a game", "make me a game"), ("♟  New chess game", "let's play chess"), ("♟  Learn a chess opening", "teach me the italian game"), ("♟  Review my last chess game", "review my last chess game"),
       ("♟  Practise my biggest chess mistake", "let me practise my biggest mistake from my last chess game"),
       ("☀  Morning briefing", "give me my briefing"), ("🖥  How is my PC doing?", "how is my PC doing?"),
       ("✉  Important emails", "did I miss any important email?"), ("🕌  Next prayer", "when is the next prayer?"),
       ("⚽  Football today", "what football matches are on today?")] + [
       (f"{m.icon}  {m.name} mood", f"{m.name.lower()} mood") for m in moods.MOODS.values()]


def items(app):
    """[(text, search words, action)]"""
    from ui.app import NAV
    out = [(f"{icon}  {name}", f"{name} page open", lambda n=name: app._go(n)) for name, icon in NAV]
    off = [w for part, w in (("chess", "chess"), ("prayer", "Prayer"), ("football", "Football")) if not config.feature(part)]
    out += [(text, f"{text} {say}", lambda s=say: (app._go("Chat"), events.typed.put(s))) for text, say in ASK if not any(w in text for w in off)]
    out += [("■  Stop everything", "stop cancel quiet silence", app._stop),
            ("🎙  Microphone on / off", "microphone mic mute unmute", app._toggle_mic),
            ("⏸  Pause / resume background activity", "background pause resume notifications", app._background_flip)]
    out += [(f"⚙  {label}", f"setting {title} {label} {key}", lambda k=key: (app._go("Settings"), app.settings_page.show(k)))
            for title, rows in SECTIONS for key, label, _ in rows]
    return out


def find(all_items, text, most=9):
    """Best matches first: the name starts with it, a word starts with it, it is somewhere inside."""
    words = text.lower().split()
    scored = []
    for n, it in enumerate(all_items):
        name = it[0].split("  ", 1)[-1].lower()
        hay = name + " " + it[1].lower()
        if not all(w in hay for w in words):
            continue
        rank = 0 if name.startswith(text.lower().strip()) else 1 if all(
            any(h.startswith(w) for h in name.split()) for w in words) else 2 if all(w in name for w in words) else 3
        scored.append((rank, n, it))
    return [it for _, _, it in sorted(scored, key=lambda x: x[:2])[:most]]


class Palette(ctk.CTkToplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app, self.all, self.at, self.shown = app, items(app), 0, []
        self.withdraw(); self.overrideredirect(True)
        self.configure(fg_color=P["LINE"])
        box = ctk.CTkFrame(self, fg_color=P["PANEL"], corner_radius=0)
        box.pack(fill="both", expand=True, padx=1, pady=1)
        self.entry = ctk.CTkEntry(box, height=46, border_width=0, fg_color=P["PANEL"], text_color=P["TEXT"],
                                  font=ctk.CTkFont(theme.FONT, 16))
        self.entry.pack(fill="x", padx=12, pady=(8, 4))
        self.list = ctk.CTkFrame(box, fg_color="transparent")
        self.list.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.lines = []
        for i in range(10):
            b = ctk.CTkButton(self.list, text="", anchor="w", height=34, corner_radius=8, fg_color="transparent",
                              hover_color=P["PANEL2"], text_color=P["TEXT"], font=ctk.CTkFont(theme.FONT, 13),
                              command=lambda i=i: self.run(i))
            self.lines.append(b)
        ctk.CTkLabel(box, text="↑ ↓ choose    Enter open    Esc close", text_color=P["DIM"],
                     font=ctk.CTkFont(theme.FONT, 11)).pack(anchor="w", padx=16, pady=(0, 6))
        w, h = 580, 456
        x = app.winfo_rootx() + (app.winfo_width() - w) // 2
        self.geometry(f"{w}x{h}+{x}+{app.winfo_rooty() + 90}")
        self.entry.bind("<KeyRelease>", self._typed)
        self.entry.bind("<Down>", lambda e: self.move(1)); self.entry.bind("<Up>", lambda e: self.move(-1))
        self.entry.bind("<Return>", lambda e: self.run(self.at)); self.entry.bind("<Escape>", lambda e: self.close())
        self.bind("<FocusOut>", lambda e: self.after(120, self._lost))
        self._last = None
        self.update_list("")
        self.deiconify(); self.lift(); self.after(30, self.entry.focus_force)

    def _lost(self):
        try:
            f = self.focus_get()
            if f is None or f.winfo_toplevel() is not self:
                self.close()
        except (tk.TclError, KeyError):
            pass

    def _typed(self, e):
        if self.entry.get() != self._last:
            self.update_list(self.entry.get())

    def update_list(self, text):
        self._last, self.at = text, 0
        self.shown = find(self.all, text)
        if text.strip():
            self.shown = self.shown + [(f"➤  Ask Jarvis:  {text.strip()}", "", lambda s=text.strip(): (
                self.app._go("Chat"), events.typed.put(s)))]
        self.paint()

    def paint(self):
        for i, b in enumerate(self.lines):
            if i < len(self.shown):
                b.configure(text=self.shown[i][0][:78], fg_color=P["PANEL2"] if i == self.at else "transparent")
                b.pack(fill="x", pady=1)
            else:
                b.pack_forget()

    def move(self, step):
        if self.shown:
            self.at = (self.at + step) % len(self.shown); self.paint()
        return "break"

    def run(self, i):
        if i < len(self.shown):
            act = self.shown[i][2]
            self.close(); act()

    def close(self):
        self.app._palette = None
        try:
            self.destroy()
        except tk.TclError:
            pass
