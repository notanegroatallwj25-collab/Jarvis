"""The list of AI services with their keys: get one, paste it, test it. In the setup window and on the Settings page."""
import threading, webbrowser
import customtkinter as ctk
from core import keys
from ui import theme
from ui.theme import c, t
P = theme.P


class KeysPanel(ctk.CTkFrame):
    """changed: called after a key was saved or removed."""
    def __init__(self, parent, changed=None, first=3):
        super().__init__(parent, fg_color="transparent")
        self.changed, self.rows, self.first = changed, {}, first
        self.grid_columnconfigure(0, weight=1)
        for n, s in enumerate(keys.SERVICES):
            if n < first or keys.has(s[0]):
                self._row(s)
        self.more = ctk.CTkButton(self, text=t("More services (also OpenAI and Claude)"), height=32, corner_radius=10, fg_color=P["PANEL2"],
                                  hover_color=P["LINE"], text_color=P["DIM"], command=self._show_all)
        if len(self.rows) < len(keys.SERVICES):
            self.more.grid(row=99, column=0, sticky="w", pady=(4, 2))

    def _show_all(self):
        self.more.grid_forget()
        for s in keys.SERVICES:
            if s[0] not in self.rows:
                self._row(s)

    def _row(self, service):
        sid, name, link, about, free = service
        box = ctk.CTkFrame(self, fg_color=P["PANEL2"], corner_radius=12)
        box.grid(row=len(self.rows), column=0, sticky="ew", pady=4)
        box.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(box, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=3, sticky="ew", padx=14, pady=(8, 0))
        ctk.CTkLabel(top, text=name, text_color=P["TEXT"], font=ctk.CTkFont(theme.FONT, 14, "bold")).pack(side="left")
        ctk.CTkLabel(top, text=t("free") if free else t("paid"), text_color=P["GOOD"] if free else P["WARN"], font=ctk.CTkFont(theme.FONT, 11)).pack(
            side="left", padx=8)
        ctk.CTkLabel(top, text=t(about), text_color=P["DIM"], font=ctk.CTkFont(theme.FONT, 12)).pack(side="left", padx=4)
        entries = {}
        need = keys.names(sid)
        for i, secret in enumerate(need):
            hint = t("Paste the key here") if i == 0 else t("Account id")
            e = ctk.CTkEntry(box, placeholder_text=hint, show="•" if i == 0 else "", height=34, fg_color=P["BG"], border_color=P["LINE"], text_color=P["TEXT"])
            e.grid(row=1 + i, column=0, sticky="ew", padx=(14, 6), pady=(4, 2))
            e.bind("<Return>", lambda ev, s=sid: self.save(s))
            entries[secret] = e
        side = ctk.CTkFrame(box, fg_color="transparent")
        side.grid(row=1, column=1, padx=(0, 10))
        get = ctk.CTkButton(side, text=t("Get a key"), width=92, height=34, corner_radius=10, fg_color=P["BG"], hover_color=P["LINE"], text_color=P["TEXT"],
                            command=lambda: webbrowser.open(link))
        get.pack(side="left", padx=3)
        go = ctk.CTkButton(side, text=t("Test and save"), width=112, height=34, corner_radius=10, fg_color=P["ACCENT2"], hover_color=P["ACCENT"],
                           text_color=c("#06202a"), command=lambda: self.save(sid))
        go.pack(side="left", padx=3)
        gone = ctk.CTkButton(side, text="✕", width=34, height=34, corner_radius=10, fg_color=P["BG"], hover_color=c("#3a1d24"), text_color=P["DIM"],
                             command=lambda: self.remove(sid))
        gone.pack(side="left", padx=3)
        note = ctk.CTkLabel(box, text="", text_color=P["DIM"], anchor="w", justify="left", wraplength=640, font=ctk.CTkFont(theme.FONT, 12))
        note.grid(row=1 + len(need), column=0, columnspan=3, sticky="ew", padx=14, pady=(0, 6))
        self.rows[sid] = {"entries": entries, "note": note, "go": go, "gone": gone}
        if keys.has(sid):
            self.tell(sid, "✓ " + t("A key is saved. Paste a new one to replace it."), P["GOOD"])

    def tell(self, sid, text, color):
        self.rows[sid]["note"].configure(text=text, text_color=color)

    def typed(self, sid):
        return {n: keys.tidy(e.get()) for n, e in self.rows[sid]["entries"].items() if e.get().strip()}

    def save(self, sid):
        """Test it with a real question first; a wrong key is not saved."""
        new, row = self.typed(sid), self.rows[sid]
        if not new:
            self.tell(sid, t("Paste a key first."), P["WARN"])
            return
        row["go"].configure(state="disabled", text=t("Testing..."))
        box = {}

        def work():
            try:
                box["r"] = keys.test(sid, new)
                if box["r"][0] is not False:
                    keys.save(new)
            except Exception as e:
                box["r"] = (False, f"Not saved: {type(e).__name__}")
        th = threading.Thread(target=work, daemon=True)
        th.start()

        def wait():
            if not self.winfo_exists():
                return
            if th.is_alive():
                self.after(100, wait)
                return
            ok, said = box["r"]
            row["go"].configure(state="normal", text=t("Test and save"))
            self.tell(sid, ("✓ " if ok else "") + t(said) + ("  " + t("Saved, encrypted on this PC.") if ok is not False else ""),
                      P["GOOD"] if ok else P["WARN"] if ok is None else P["BAD"])
            if ok is not False:
                for e in row["entries"].values():
                    e.delete(0, "end")
                self.focus_set()
                if self.changed:
                    self.changed()
        wait()

    def remove(self, sid):
        if not keys.has(sid):
            return
        row = self.rows[sid]
        if row["gone"].cget("text") == "✕":                      # one more click, so it never happens by accident
            row["gone"].configure(text="✕ ?", text_color=P["BAD"])
            self.tell(sid, t("Press again to delete this key from Jarvis."), P["WARN"])
            self.after(4000, lambda: self.winfo_exists() and row["gone"].configure(text="✕", text_color=P["DIM"]))
            return
        keys.remove(sid)
        row["gone"].configure(text="✕", text_color=P["DIM"])
        self.tell(sid, t("Removed."), P["DIM"])
        if self.changed:
            self.changed()
