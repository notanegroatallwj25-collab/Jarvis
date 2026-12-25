"""Extra pages of the Jarvis window: Files (organize with preview, Confirm, Undo) and System (live graphs).
Slow work runs in threads; results come back to the window with app.after, so the window never freezes."""
import os, re, threading, time
import customtkinter as ctk
from core import organizer
from ui import theme
from ui.theme import c, t
BG, PANEL2, LINE, CARD = theme.P["BG"], theme.P["PANEL2"], theme.P["LINE"], theme.P["CARD"]
ACCENT, ACCENT2, TEXT, DIM = theme.P["ACCENT"], theme.P["ACCENT2"], theme.P["TEXT"], theme.P["DIM"]
GOOD, WARN, BAD, VIOLET = theme.P["GOOD"], theme.P["WARN"], theme.P["BAD"], theme.P["VIOLET"]
FONT = theme.FONT



def _bg(app, work, done):
    """Run work() in a thread, then done(result_or_exception) in the window thread."""
    def run():
        try:
            r = work()
        except Exception as e:
            r = e
        app.after(0, lambda: done(r))
    threading.Thread(target=run, daemon=True).start()


# ================================================================= Files
class FilesPage:
    FOLDERS = ["Downloads", "Desktop", "Documents", "Pictures", "Videos"]

    def __init__(self, app, tab):
        self.app, self.plan = app, None
        tab.grid_columnconfigure(0, weight=1); tab.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.folder = ctk.CTkComboBox(top, values=self.FOLDERS, width=170, height=36, fg_color=PANEL2,
                                      border_color=LINE, button_color=LINE)
        self.folder.set("Downloads"); self.folder.pack(side="left", padx=(0, 8))
        self.rename = ctk.CTkCheckBox(top, text="Tidy names", text_color=DIM, fg_color=ACCENT2)
        self.rename.select(); self.rename.pack(side="left", padx=(0, 8))
        self.scan_btn = ctk.CTkButton(top, text="Scan & preview", width=130, height=36, fg_color=ACCENT2,
                                      text_color=BG, hover_color=ACCENT, command=self.scan)
        self.scan_btn.pack(side="left", padx=(0, 8))
        self.confirm_btn = ctk.CTkButton(top, text="✔  Confirm", width=110, height=36, fg_color=c("#15803d"),
                                         hover_color=GOOD, state="disabled", command=self.confirm)
        self.confirm_btn.pack(side="left", padx=(0, 8))
        self.undo_btn = ctk.CTkButton(top, text="↶  Undo last", width=110, height=36, fg_color=PANEL2,
                                      hover_color=LINE, command=self.undo)
        self.undo_btn.pack(side="left")
        self.box = ctk.CTkTextbox(tab, wrap="none", font=ctk.CTkFont("Consolas", 12), fg_color=BG, text_color=TEXT,
                                  corner_radius=12)
        self.box.grid(row=1, column=0, sticky="nsew")
        self.note = ctk.CTkLabel(tab, text="Nothing changes until you press Confirm. Every change can be undone.",
                                 text_color=DIM, anchor="w")
        self.note.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        self.show(self._history_text())

    def show(self, text):
        self.box.configure(state="normal"); self.box.delete("1.0", "end"); self.box.insert("end", text)
        self.box.configure(state="disabled")

    def _path(self):
        from tools.files import resolve
        name = self.folder.get().strip()
        return resolve(name.lower() if name in self.FOLDERS else name)

    def _history_text(self):
        h = organizer.history()
        if not h:
            return "Pick a folder and press 'Scan & preview'.\n\nHistory: nothing organized yet."
        return "Pick a folder and press 'Scan & preview'.\n\nHistory:\n" + "\n".join(
            f"  #{r['id']}  {r['started'][:16]}  {r['status']:<8} moved {r['moved']:<5} skipped {r['skipped']:<4} {r['folder']}"
            for r in h)

    def scan(self):
        self.scan_btn.configure(state="disabled", text="Scanning..."); self.confirm_btn.configure(state="disabled")
        rename = bool(self.rename.get())

        def done(r):
            self.scan_btn.configure(state="normal", text="Scan & preview")
            if isinstance(r, Exception):
                self.plan = None; self.show(f"Could not scan: {r}"); return
            self.plan = r
            self.show(organizer.preview(r, 400))
            if r["actions"]:
                self.confirm_btn.configure(state="normal")
                self.note.configure(text=f"Plan #{r['id']}: press Confirm to carry it out.", text_color=WARN)
        _bg(self.app, lambda: organizer.plan(self._path(), rename=rename), done)

    def confirm(self):
        if not self.plan:
            return
        self.confirm_btn.configure(state="disabled", text="Working...")
        pid = self.plan["id"]

        def done(r):
            self.confirm_btn.configure(text="✔  Confirm")
            self.plan = None
            self.show((f"Failed: {r}" if isinstance(r, Exception) else str(r)) + "\n\n" + self._history_text())
            self.note.configure(text="Done. 'Undo last' puts everything back.", text_color=GOOD)
        _bg(self.app, lambda: organizer.apply(pid), done)

    def undo(self):
        self.undo_btn.configure(state="disabled")

        def done(r):
            self.undo_btn.configure(state="normal")
            self.show((f"Nothing undone: {r}" if isinstance(r, Exception) else str(r)) + "\n\n" + self._history_text())
        _bg(self.app, lambda: organizer.undo("last"), done)


# ================================================================= System (live graphs)
class Graph:
    """A small live line graph on a canvas. series: [(values, colour, label)]."""

    def __init__(self, parent, title, unit, fixed_max=None, height=120):
        self.frame = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12, border_width=1, border_color=LINE)
        self.title = ctk.CTkLabel(self.frame, text=title, text_color=TEXT, font=ctk.CTkFont(FONT, 13, "bold"), anchor="w")
        self.title.pack(fill="x", padx=12, pady=(8, 0))
        self.value = ctk.CTkLabel(self.frame, text="–", text_color=DIM, font=ctk.CTkFont("Consolas", 12), anchor="w")
        self.value.pack(fill="x", padx=12)
        import tkinter as tk
        self.canvas = tk.Canvas(self.frame, height=height, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.unit, self.fixed_max = unit, fixed_max

    def draw(self, series, text):
        cv = self.canvas
        cv.delete("all")
        w, h = max(cv.winfo_width(), 50), max(cv.winfo_height(), 30)
        for i in range(1, 4):                                   # light grid
            y = h * i / 4
            cv.create_line(0, y, w, y, fill=c("#1a2130"))
        top = self.fixed_max or max([max(v) for v, _, _ in series if v] + [1]) * 1.15
        for values, colour, _ in series:
            if len(values) < 2:
                continue
            step = w / (len(values) - 1)
            pts = []
            for i, v in enumerate(values):
                pts += [i * step, h - 2 - (h - 4) * min(v, top) / top]
            cv.create_line(*pts, fill=colour, width=2, smooth=True)
        if not self.fixed_max:
            cv.create_text(w - 4, 4, text=f"{top:.0f} {self.unit}", anchor="ne", fill=DIM, font=("Consolas", 9))
        self.value.configure(text=text)


class SystemPage:
    def __init__(self, app, tab):
        self.app, self.tab = app, tab
        tab.grid_columnconfigure((0, 1), weight=1, uniform="col")
        tab.grid_rowconfigure((0, 1), weight=1)
        self.cpu = Graph(tab, "CPU", "%", 100); self.cpu.frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 6))
        self.ram = Graph(tab, "Memory (RAM)", "%", 100); self.ram.frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=(0, 6))
        self.net = Graph(tab, "Network", "KB/s"); self.net.frame.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=6)
        self.gpu = Graph(tab, "GPU", "%", 100); self.gpu.frame.grid(row=1, column=1, sticky="nsew", padx=(6, 0), pady=6)
        low = ctk.CTkFrame(tab, fg_color="transparent")
        low.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        low.grid_columnconfigure((0, 1), weight=1, uniform="low")
        self.disks = ctk.CTkFrame(low, fg_color=CARD, corner_radius=12, border_width=1, border_color=LINE)
        self.disks.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.disk_rows = {}
        self.facts = ctk.CTkLabel(self.disks, text="", text_color=DIM, justify="left", anchor="w",
                                  font=ctk.CTkFont("Consolas", 12))
        self.facts.pack(side="bottom", fill="x", padx=12, pady=(4, 10))
        ctk.CTkLabel(self.disks, text="Storage and PC", text_color=TEXT, font=ctk.CTkFont(FONT, 13, "bold"),
                     anchor="w").pack(fill="x", padx=12, pady=(8, 2))
        self.procs = ctk.CTkTextbox(low, height=170, fg_color=CARD, text_color=TEXT, corner_radius=12, border_width=1,
                                    border_color=LINE, font=ctk.CTkFont("Consolas", 12), wrap="none")
        self.procs.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        care = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=12, border_width=1, border_color=LINE)
        care.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.care_lbl = ctk.CTkLabel(care, text="", text_color=DIM, anchor="w", justify="left", wraplength=640,
                                     font=ctk.CTkFont(FONT, 12))
        self.care_lbl.pack(side="left", fill="x", expand=True, padx=12, pady=8)
        for text, fn in (("Restore...", self._restore), ("Back up now", self._backup), ("Run self-test", self._test)):
            ctk.CTkButton(care, text=text, width=110, height=30, corner_radius=15, fg_color=PANEL2, text_color=TEXT,
                          hover_color=LINE, command=fn).pack(side="right", padx=(0, 8))
        self._care_text()
        self.visible = False

    def _care_text(self, extra=""):
        from core import backup
        st = backup.state()
        bs = backup.backups()
        last = f"last backup {bs[0]['made']:%a %d %b %H:%M}, {len(bs)} kept" if bs else "no backup yet"
        res = st.get("last_health_results") or []
        bad = [r for r in res if r[1] != "ok"]
        test = ("self-test: not run yet" if not res else "self-test: all fine" if not bad else
                "self-test: " + "; ".join(f"{n}: {d}" for n, _, d in bad[:2]))
        self.care_lbl.configure(text=(extra + "\n" if extra else "") + f"Backups and health · {last} · {test}")

    def _backup(self):
        from core import backup
        self.care_lbl.configure(text="Backing up...")
        _bg(self.app, lambda: backup.make("manual"), lambda r: self._care_text(f"BACKUP FAILED: {r}" if isinstance(r, Exception)
                                                                  else f"Backed up {r['files']} files, checked."))

    def _test(self):
        from core import health, backup
        self.care_lbl.configure(text="Running the self-test...")

        def work():
            res = health.run(full=False)
            backup._state_set(last_health_results=res)
            return res
        _bg(self.app, work, lambda res: self._care_text(f"Self-test could not run: {res}" if isinstance(res, Exception)
                                                        else health.summary(res)[:300]))

    def _restore(self):
        """Restoring replaces his data: a list to pick from, then a clear yes/no."""
        from core import backup
        from tkinter import messagebox
        bs = backup.backups()
        if not bs:
            messagebox.showinfo("Restore", "There are no backups yet."); return
        win = ctk.CTkToplevel(self.app); win.title("Restore a backup"); win.geometry("460x420"); win.grab_set()
        ctk.CTkLabel(win, text="Pick a backup. What is there now is saved first, so this can be undone.",
                     wraplength=420, text_color=TEXT).pack(padx=14, pady=(14, 6))
        box = ctk.CTkScrollableFrame(win, height=260); box.pack(fill="both", expand=True, padx=14)

        def go(b):
            if messagebox.askyesno("Restore", f"Replace your Jarvis data and settings with the backup from "
                                   f"{b['made']:%A %d %B %H:%M}?", parent=win):
                win.destroy()
                _bg(self.app, lambda: backup.restore(b["path"]),
                    lambda r: self._care_text(f"RESTORE FAILED (nothing was changed if the backup was refused): {r}"
                                              if isinstance(r, Exception) else f"Restored {len(r['restored'])} files. "
                                              "Restart Jarvis to be sure every part uses them."))
        for b in bs[:20]:
            ctk.CTkButton(box, text=f"{b['made']:%a %d %b %H:%M}   ({b['kind']}, {b['bytes'] // 1024} KB)", anchor="w",
                          fg_color=PANEL2, text_color=TEXT, hover_color=LINE, command=lambda b=b: go(b)).pack(fill="x", pady=2)

    def start(self):
        self.visible = True
        self._tick()

    def stop(self):
        self.visible = False

    def _tick(self):
        from core import sysmon
        if not self.visible:
            return
        sysmon.touch()
        try:
            self._draw(*sysmon.snapshot())
        except Exception as e:
            self.facts.configure(text=f"(could not draw: {e})")
        self.app.after(1000, self._tick)

    def _draw(self, d, info):
        from core import sysmon
        last = lambda k: d[k][-1] if d[k] else 0
        cores = info.get("cores") or []
        self.cpu.draw([(d["cpu"], ACCENT, "cpu")], f"{last('cpu'):5.1f} %   {len(cores)} cores, busiest {max(cores or [0]):.0f} %")
        import psutil
        vm = psutil.virtual_memory()
        self.ram.draw([(d["ram"], VIOLET, "ram")], f"{last('ram'):5.1f} %   {vm.used / 1e9:.1f} of {vm.total / 1e9:.1f} GB")
        self.net.draw([(d["down"], GOOD, "down"), (d["up"], WARN, "up")],
                      f"↓ {_rate(last('down'))}   ↑ {_rate(last('up'))}   (green down, yellow up)")
        if d["gpu"]:
            self.gpu.draw([(d["gpu"], ACCENT, "load"), (d["gpu_temp"], BAD, "temp")],
                          f"{last('gpu'):3.0f} % load   {last('gpu_temp'):.0f} °C (red)   {(info.get('gpu_name') or '').replace('NVIDIA GeForce ', '')}")
        else:
            self.gpu.draw([], "No NVIDIA GPU readings on this PC")
        for dk in info.get("disks", []):
            row = self.disk_rows.get(dk["drive"])
            if row is None:
                f = ctk.CTkFrame(self.disks, fg_color="transparent"); f.pack(fill="x", padx=12, pady=2)
                name = ctk.CTkLabel(f, text=dk["drive"], width=34, anchor="w", text_color=TEXT); name.pack(side="left")
                bar = ctk.CTkProgressBar(f, height=10, fg_color=LINE); bar.pack(side="left", fill="x", expand=True, padx=6)
                txt = ctk.CTkLabel(f, text="", width=150, anchor="e", text_color=DIM, font=ctk.CTkFont("Consolas", 11))
                txt.pack(side="left")
                row = self.disk_rows[dk["drive"]] = (bar, txt)
            bar, txt = row
            bar.set(dk["percent"] / 100)
            bar.configure(progress_color=BAD if dk["percent"] > 90 else WARN if dk["percent"] > 75 else GOOD)
            txt.configure(text=f"{dk['total_gb'] - dk['used_gb']:.0f} GB free of {dk['total_gb']:.0f}")
        b = sysmon.battery()
        bat = "no battery (desktop PC)" if not b else f"{b['percent']} %" + (" charging" if b["plugged"] else
                                                                         f", about {b['left_min']} min left" if b["left_min"] else "")
        disk_io = f"disk read {last('read'):.1f} MB/s, write {last('write'):.1f} MB/s" if d["read"] else ""
        self.facts.configure(text=f"Up for {sysmon.uptime()}\nBattery: {bat}\nCPU temperature: not reported by Windows "
                                  f"on this PC\n{disk_io}")
        lines = [f"{'Busiest programs':<28}{'CPU':>7}{'RAM':>10}"] + [
            f"{p['name'][:27]:<28}{p['cpu']:>6.1f}%{p['ram_mb']:>8} MB" for p in info.get("processes", [])]
        self.procs.configure(state="normal"); self.procs.delete("1.0", "end"); self.procs.insert("end", "\n".join(lines))
        self.procs.configure(state="disabled")


def _rate(kb):
    return f"{kb / 1000:.1f} MB/s" if kb >= 1000 else f"{kb:.0f} KB/s"


# ================================================================= Prayer
class PrayerPage:
    def __init__(self, app, tab):
        from core import prayer
        self.app, self.p = app, prayer
        tab.grid_columnconfigure(0, weight=1); tab.grid_columnconfigure(1, weight=1)
        head = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=14, border_width=1, border_color=LINE)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        self.next_lbl = ctk.CTkLabel(head, text="", font=ctk.CTkFont(theme.title_font_name(), 22), text_color=TEXT, anchor="w")
        self.next_lbl.pack(fill="x", padx=16, pady=(12, 0))
        self.count_lbl = ctk.CTkLabel(head, text="", font=ctk.CTkFont("Consolas", 30, "bold"), text_color=ACCENT, anchor="w")
        self.count_lbl.pack(fill="x", padx=16)
        self.method_lbl = ctk.CTkLabel(head, text="", text_color=DIM, anchor="w", justify="left", wraplength=640)
        self.method_lbl.pack(fill="x", padx=16, pady=(0, 12))
        self.table = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=14, border_width=1, border_color=LINE)
        self.table.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        self.rows = {}
        ctk.CTkLabel(self.table, text="Today", font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT, anchor="w").grid(
            row=0, column=0, columnspan=3, sticky="w", padx=14, pady=(10, 4))
        for i, key in enumerate(prayer.PRAYERS, start=1):
            name = ctk.CTkLabel(self.table, text=f"{prayer.NAMES[key]}  {prayer.NAMES_AR[key]}", anchor="w", width=150,
                                text_color=TEXT, font=ctk.CTkFont(FONT, 15))
            name.grid(row=i, column=0, sticky="w", padx=14, pady=6)
            at = ctk.CTkLabel(self.table, text="", width=90, text_color=TEXT, font=ctk.CTkFont("Consolas", 16))
            at.grid(row=i, column=1, padx=6)
            btn = ctk.CTkButton(self.table, text="Mark prayed", width=130, height=32, corner_radius=16,
                                command=lambda k=key: self._toggle(k))
            btn.grid(row=i, column=2, padx=(6, 14), pady=6)
            self.rows[key] = (name, at, btn)
        self.sun_lbl = ctk.CTkLabel(self.table, text="", text_color=DIM, anchor="w")
        self.sun_lbl.grid(row=7, column=0, columnspan=3, sticky="w", padx=14, pady=(4, 12))
        self.hist = ctk.CTkTextbox(tab, fg_color=CARD, text_color=TEXT, corner_radius=14, border_width=1, border_color=LINE,
                                   font=ctk.CTkFont("Consolas", 13))
        self.hist.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        tab.grid_rowconfigure(1, weight=1)
        self.visible = False
        self.refresh()

    def _toggle(self, key):
        done = key in self.p.done_on()
        self.p.mark_done(key, done=not done)
        self.refresh()

    def refresh(self):
        p = self.p
        try:
            t, done, now = p.times(), p.done_on(), p.now_local()
            for key, (name, at, btn) in self.rows.items():
                at.configure(text=p.fmt(t[key]))
                if key in done:
                    btn.configure(text=f"✔ Prayed {done[key]}", fg_color=c("#15803d"), hover_color=GOOD)
                else:
                    started = t[key] <= now
                    btn.configure(text="Mark prayed", fg_color=ACCENT2 if started else PANEL2,
                                  hover_color=ACCENT if started else LINE)
                name.configure(text_color=ACCENT if key == p.current_prayer(now) else TEXT)
            self.sun_lbl.configure(text=f"Sunrise {p.fmt(t['sunrise'])}")
            self.method_lbl.configure(text="Method: " + p.describe_method())
            lines = ["Last 7 days (prayed / 5)"]
            for r in p.history(7):
                marks = "".join("●" if k in r["done"] else "○" for k in p.PRAYERS)
                lines.append(f"{r['date']}  {marks}  {len(r['done'])}/5")
            lines.append("\nOrder: Fajr Dhuhr Asr Maghrib Isha\n● prayed   ○ not marked")
            self.hist.configure(state="normal"); self.hist.delete("1.0", "end"); self.hist.insert("end", "\n".join(lines))
            self.hist.configure(state="disabled")
        except Exception as e:
            self.method_lbl.configure(text=f"Prayer times are not available: {e}")

    def tick(self):
        """Called every second by the window (also when this page is hidden: the sidebar shows the countdown)."""
        p = self.p
        try:
            key, at, left = p.countdown()
            self.next_lbl.configure(text=f"Next: {p.NAMES[key]}  {p.NAMES_AR[key]}  at {p.fmt(at)}")
            self.count_lbl.configure(text=left)
            return f"{p.NAMES[key]} {p.fmt(at)} · in {left}"
        except Exception:
            return ""


# ================================================================= Football
class FootballPage:
    """Live matches, today / tomorrow, his clubs, countdowns, Watch buttons. Data comes from the
    football cache (core.football); refreshing runs in a thread every minute while the page is open."""
    CLUB_COLORS = {"83": ("#A50044", c("#004D98")), "20232": ("#F7B5CD", c("#231F20"))}

    def __init__(self, app, tab):
        from core import football
        self.app, self.fb = app, football
        self.data = None
        self.visible = False
        self._busy = False
        tab.grid_columnconfigure(0, weight=1); tab.grid_columnconfigure(1, weight=1); tab.grid_rowconfigure(2, weight=1)
        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.status = ctk.CTkLabel(bar, text="Loading football...", text_color=DIM, anchor="w")
        self.status.pack(side="left")
        ctk.CTkButton(bar, text="Refresh", width=90, height=30, corner_radius=15, fg_color=PANEL2, hover_color=LINE,
                      command=lambda: self.refresh(force=True)).pack(side="right")
        self.day = ctk.CTkSegmentedButton(bar, values=["Live", "Today", "Tomorrow"], command=lambda v: self._render())
        self.day.set("Today"); self.day.pack(side="right", padx=8)
        self.clubs = {}
        for col, fav in enumerate(football.favorites()[:2]):
            c1, c2 = self.CLUB_COLORS.get(fav["id"], (ACCENT2, VIOLET))
            card = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=16, border_width=2, border_color=c1)
            card.grid(row=1, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0), pady=(0, 10))
            head = ctk.CTkFrame(card, fg_color=c2, corner_radius=12, height=6)
            head.pack(fill="x", padx=10, pady=(10, 0))
            name = ctk.CTkLabel(card, text=fav["name"], font=ctk.CTkFont(FONT, 18, "bold"), text_color=TEXT, anchor="w")
            name.pack(fill="x", padx=14, pady=(6, 0))
            live = ctk.CTkLabel(card, text="", font=ctk.CTkFont(FONT, 15, "bold"), text_color=BAD, anchor="w")
            live.pack(fill="x", padx=14)
            nxt = ctk.CTkLabel(card, text="", text_color=TEXT, anchor="w", justify="left", wraplength=430)
            nxt.pack(fill="x", padx=14)
            count = ctk.CTkLabel(card, text="", font=ctk.CTkFont("Consolas", 22, "bold"), text_color=ACCENT, anchor="w")
            count.pack(fill="x", padx=14)
            info = ctk.CTkLabel(card, text="", text_color=DIM, anchor="w", justify="left", wraplength=430)
            info.pack(fill="x", padx=14, pady=(2, 4))
            light = int(c1[1:3], 16) * 0.3 + int(c1[3:5], 16) * 0.59 + int(c1[5:7], 16) * 0.11 > 150
            btn = ctk.CTkButton(card, text="Watch (official)", width=150, height=30, corner_radius=15, fg_color=c1,
                                hover_color=c2, text_color=c("#111111") if light else c("#ffffff"),
                                command=lambda t=fav["name"]: self._watch(team=t))
            btn.pack(anchor="w", padx=14, pady=(0, 12))
            self.clubs[fav["id"]] = dict(live=live, next=nxt, count=count, info=info, btn=btn, kick=None)
        self.list = ctk.CTkScrollableFrame(tab, fg_color=CARD, corner_radius=16, border_width=1, border_color=LINE)
        self.list.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.list.grid_columnconfigure(1, weight=1)
        self._rows = []

    # data ------------------------------------------------------------
    def refresh(self, force=False):
        if self._busy:
            return
        self._busy = True
        fb = self.fb

        def work():
            import datetime as dt
            if force:
                with fb._lock:
                    for k in list(fb._load_cache()):
                        fb._load_cache()[k]["t"] = 0       # make everything due, the old copy stays as a backup
            today = dt.datetime.now(fb.tz()).date()
            out = {"today": fb.day_matches(today), "tomorrow": fb.day_matches(today + dt.timedelta(days=1)),
                   "clubs": {}}
            for f in fb.favorites()[:2]:
                try:
                    out["clubs"][f["id"]] = fb.club(f["id"])
                except Exception as e:
                    out["clubs"][f["id"]] = e
            return out

        def done(r):
            self._busy = False
            if isinstance(r, Exception):
                self.status.configure(text=f"Football data not available: {r}", text_color=BAD)
                return
            self.data = r
            self._render()
        _bg(self.app, work, done)

    def _watch(self, team=None, match_id=None):
        from core import tool_registry as registry
        _bg(self.app, lambda: registry.execute_ex("watch_match", {"team": team} if team else {"match_id": match_id}),
            lambda r: self.status.configure(text=(r[0] if not isinstance(r, Exception) else str(r))[:160],
                                            text_color=GOOD if not isinstance(r, Exception) and r[1] else WARN))

    # drawing ---------------------------------------------------------
    def _render(self):
        import datetime as dt
        fb, d = self.fb, self.data
        if not d:
            return
        ms_today, probs = d["today"]
        stale = any(m.get("stale") for m in ms_today)
        clubs_ok = [c for c in d["clubs"].values() if isinstance(c, dict)]
        newest = max([m["fetched"] for m in ms_today] + [c["fetched"] for c in clubs_ok] or [0])
        stale = stale or any(c["stale"] for c in clubs_ok)
        upd = dt.datetime.fromtimestamp(newest).strftime("%H:%M") if newest else "never"
        self.status.configure(text=(f"OUTDATED (no connection): last updated {upd}" if stale else
                                    f"Live data from ESPN, updated {upd} · times in {fb.tz().key}")
                              + (f" · {len(probs)} competitions not loaded" if probs and not ms_today else ""),
                              text_color=WARN if stale else DIM)
        for fid, w in self.clubs.items():
            c = d["clubs"].get(fid)
            if isinstance(c, Exception) or not c:
                w["next"].configure(text=f"Not available: {c}"); continue
            if c["live"]:
                m = c["live"][0]
                w["live"].configure(text=f"● LIVE  {m['home']['name']} {m['home']['score']}-{m['away']['score']} "
                                         f"{m['away']['name']}  {m['status'] or m['minute']}")
            else:
                w["live"].configure(text="")
            if c["next"]:
                m = c["next"][0]
                w["next"].configure(text="Next: " + fb.describe(m, with_day=True))
                w["kick"] = fb.kick_local(m) if m["time_confirmed"] else None
            else:
                w["next"].configure(text="No upcoming match listed yet."); w["kick"] = None
            parts = []
            if c["table"]:
                t = c["table"]
                parts.append(f"{t['league']}{' ' + t['group'] if re.search(r'(?i)conference|group', t.get('group') or '') else ''}: "
                             f"#{t['rank']}, {t['points']} pts")
            if c["form"]:
                parts.append("Form " + " ".join(c["form"]))
            if c["results"]:
                parts.append("Last: " + fb.describe(c["results"][0]).split(" - ")[0])
            w["info"].configure(text="   ·   ".join(parts))
        for r in self._rows:
            r.destroy()
        self._rows = []
        view = self.day.get()
        if view == "Live":
            ms = [m for m in ms_today if m["state"] == "in"]
        elif view == "Tomorrow":
            ms = d["tomorrow"][0]
        else:
            ms = ms_today
        if not ms:
            lab = ctk.CTkLabel(self.list, text="No live matches right now." if view == "Live" else "No matches in the "
                               "major competitions.", text_color=DIM)
            lab.grid(row=0, column=0, columnspan=4, pady=20); self._rows.append(lab)
        last_comp = None
        row = 0
        for m in ms[:60]:
            comp = "Your clubs & big matches" if fb.rank(m)[0] < 2 else m["competition"]
            if comp != last_comp:
                h = ctk.CTkLabel(self.list, text=comp, text_color=VIOLET, font=ctk.CTkFont(FONT, 13, "bold"), anchor="w")
                h.grid(row=row, column=0, columnspan=4, sticky="w", padx=10, pady=(10, 2)); self._rows.append(h)
                row += 1; last_comp = comp
            k = fb.kick_local(m)
            if m["state"] == "in":
                left, color = f"● {m['status'] or m['minute']}", BAD
            elif m["state"] == "post":
                left, color = m["status"] or "FT", DIM
            else:
                left, color = (fb.fmt_time(k) if k and m["time_confirmed"] else "TBC"), ACCENT
            a = ctk.CTkLabel(self.list, text=left, width=70, text_color=color, font=ctk.CTkFont("Consolas", 13, "bold"))
            a.grid(row=row, column=0, padx=(10, 4), pady=3, sticky="w")
            sc = (f"{m['home']['score']} - {m['away']['score']}" if m["state"] != "pre" else "vs")
            b = ctk.CTkLabel(self.list, text=f"{m['home']['name']}   {sc}   {m['away']['name']}", anchor="w",
                             text_color=TEXT, font=ctk.CTkFont(FONT, 14, "bold" if fb.is_favorite(m) else "normal"))
            b.grid(row=row, column=1, sticky="w")
            ev = fb.key_events(m)
            c = ctk.CTkLabel(self.list, text=("  ".join(ev[-3:]))[:70], text_color=DIM, anchor="w")
            c.grid(row=row, column=2, sticky="w", padx=6)
            self._rows += [a, b, c]
            if m["state"] == "in":
                wb = ctk.CTkButton(self.list, text="Watch", width=70, height=26, corner_radius=13, fg_color=ACCENT2,
                                   hover_color=ACCENT, text_color=BG, command=lambda i=m["id"]: self._watch(match_id=i))
                wb.grid(row=row, column=3, padx=8); self._rows.append(wb)
            row += 1

    def tick(self):
        """Every second while the page is open: club countdowns; every 60 s a background refresh."""
        import datetime as dt
        now = dt.datetime.now(self.fb.tz())
        for w in self.clubs.values():
            k = w.get("kick")
            if k and k > now:
                s = int((k - now).total_seconds())
                d, s = divmod(s, 86400)
                w["count"].configure(text=(f"{d}d " if d else "") + f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}")
            else:
                w["count"].configure(text="")
        if int(time.time()) % 60 == 0:
            self.refresh()


class LifePage:
    """MY LIFE OS: today's habits (tick them here), goals with progress bars, this month's money, this week's gym.
    Adding money and workouts is done by voice or chat ('I spent 25 on lunch', 'I did 3x10 bench at 60 kg')."""

    def __init__(self, app, tab):
        from core import life
        self.app, self.life = app, life
        tab.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="tile")
        self.tiles = {}
        for i, (key, label) in enumerate([("money", "Spent this month"), ("gym", "Gym days, last 7"),
                                          ("habits", "Habits today"), ("goals", "Goals in progress")]):
            f = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=14, border_width=1, border_color=LINE)
            f.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5, 0 if i == 3 else 5), pady=(0, 10))
            ctk.CTkFrame(f, height=3, corner_radius=2, fg_color=[theme.GRADIENT[0], ACCENT, VIOLET, ACCENT2][i]).pack(
                fill="x", padx=14, pady=(10, 0))
            v = ctk.CTkLabel(f, text="-", font=ctk.CTkFont(theme.title_font_name(), 24), text_color=TEXT, anchor="w")
            v.pack(fill="x", padx=14, pady=(6, 0))
            ctk.CTkLabel(f, text=label, text_color=DIM, anchor="w", font=ctk.CTkFont(FONT, 12)).pack(
                fill="x", padx=14, pady=(0, 10))
            self.tiles[key] = v
        tab.grid_rowconfigure((1, 2), weight=1)
        self.habits = self._card(tab, 1, 0, "Habits", "Tick what you did today")
        add = ctk.CTkFrame(self.habits[0], fg_color="transparent")
        add.pack(side="bottom", fill="x", padx=12, pady=(0, 10))
        self.new_habit = ctk.CTkEntry(add, placeholder_text="New habit, e.g. read 20 pages", height=32,
                                      fg_color=PANEL2, border_color=LINE, text_color=TEXT)
        self.new_habit.pack(side="left", fill="x", expand=True)
        self.new_habit.bind("<Return>", lambda e: self._add_habit())
        ctk.CTkButton(add, text=t("Add"), width=70, height=32, corner_radius=16, fg_color=ACCENT2,
                      text_color="#ffffff", command=self._add_habit).pack(side="left", padx=(6, 0))
        self.goals = self._card(tab, 1, 2, "Goals", "Say: 'my goal is to read 12 books this year'")
        self.money = self._card(tab, 2, 0, "Money", "Say: 'I spent 25 on lunch' or 'I got my salary, 3000'")
        self.gym = self._card(tab, 2, 2, "Gym", "Say: 'I did bench press, 3 sets of 10 at 60 kilos'")
        self.visible = False
        self.refresh()

    def _card(self, tab, row, col, title, hint):
        f = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=14, border_width=1, border_color=LINE)
        f.grid(row=row, column=col, columnspan=2, sticky="nsew", padx=(0 if col == 0 else 5, 0 if col == 2 else 5),
               pady=(0, 10))
        ctk.CTkLabel(f, text=t(title), font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT, anchor="w").pack(
            fill="x", padx=14, pady=(10, 0))
        ctk.CTkLabel(f, text=hint, text_color=DIM, anchor="w", font=ctk.CTkFont(FONT, 11)).pack(fill="x", padx=14)
        body = ctk.CTkScrollableFrame(f, fg_color="transparent", height=120)
        body.pack(fill="both", expand=True, padx=6, pady=(4, 6))
        return f, body

    def _clear(self, body):
        for w in body.winfo_children():
            w.destroy()

    def _line(self, body, text, color=None, size=13):
        ctk.CTkLabel(body, text=text, text_color=color or TEXT, anchor="w", justify="left", wraplength=420,
                     font=ctk.CTkFont(FONT, size)).pack(fill="x", padx=8, pady=1)

    def _add_habit(self):
        name = self.new_habit.get().strip()
        if name:
            self.life.find_habit(name, add=True)
            self.new_habit.delete(0, "end")
            self.refresh()

    def _tick(self, name, done):
        self.life.check_habit(name, done=done)
        self.refresh()

    def refresh(self):
        L = self.life
        try:
            hs, gs, m, g = L.habits_today(), L.goals(), L.money_summary(), L.gym_summary()
        except Exception as e:
            self.tiles["money"].configure(text="error")
            print("[life page]", e)
            return
        self.tiles["money"].configure(text=L.money_fmt(m["spent"]))
        self.tiles["gym"].configure(text=str(g["sessions"]))
        self.tiles["habits"].configure(text=f"{sum(h['done'] for h in hs)} / {len(hs)}" if hs else "0")
        self.tiles["goals"].configure(text=str(len(gs)))
        body = self.habits[1]; self._clear(body)
        if not hs:
            self._line(body, "No habits yet. Add one below, or tell Jarvis.", DIM)
        for h in hs:
            row = ctk.CTkFrame(body, fg_color="transparent"); row.pack(fill="x", pady=1)
            cb = ctk.CTkCheckBox(row, text=h["name"], text_color=TEXT, font=ctk.CTkFont(FONT, 14),
                                 fg_color=ACCENT2, hover_color=ACCENT, border_color=DIM,
                                 command=lambda n=h["name"], d=h["done"]: self._tick(n, not d))
            cb.pack(side="left", padx=8)
            if h["done"]:
                cb.select()
            if h["streak"]:
                ctk.CTkLabel(row, text=f"🔥 {h['streak']}", text_color=WARN, font=ctk.CTkFont(FONT, 13)).pack(
                    side="right", padx=8)
        body = self.goals[1]; self._clear(body)
        if not gs:
            self._line(body, "No goals yet.", DIM)
        for x in gs:
            self._line(body, L.goal_line(x).split(" ", 1)[1], size=13)
            bar = ctk.CTkProgressBar(body, height=8, corner_radius=4, progress_color=VIOLET, fg_color=PANEL2)
            bar.pack(fill="x", padx=10, pady=(0, 6)); bar.set(L.pct(x))
        body = self.money[1]; self._clear(body)
        if not m["rows"]:
            self._line(body, f"Nothing written down for {m['start']:%B} yet.", DIM)
        else:
            self._line(body, f"Received {L.money_fmt(m['earned'])} · balance {L.money_fmt(m['balance'])}"
                       + (f" · budget left {L.money_fmt(m['budget_left'])}" if m["budget"] else ""), DIM, 12)
            top = m["categories"][0][1] if m["categories"] else 1
            for cat, v in m["categories"][:6]:
                row = ctk.CTkFrame(body, fg_color="transparent"); row.pack(fill="x", pady=1)
                ctk.CTkLabel(row, text=cat.title(), width=90, anchor="w", text_color=TEXT).pack(side="left", padx=8)
                bar = ctk.CTkProgressBar(row, height=8, corner_radius=4, progress_color=ACCENT, fg_color=PANEL2)
                bar.pack(side="left", fill="x", expand=True); bar.set(v / top if top else 0)
                ctk.CTkLabel(row, text=L.money_fmt(v), width=90, anchor="e", text_color=DIM).pack(side="left", padx=8)
            for r in m["rows"][-4:][::-1]:
                self._line(body, f"{r['day'][5:]}  {'+' if r['kind'] == 'income' else '−'}{L.money_fmt(r['amount'])}  "
                           f"{r['note'] or r['category']}", DIM, 12)
        body = self.gym[1]; self._clear(body)
        if not g["rows"]:
            last = g["last"]
            self._line(body, "No workouts this week." + (f" Last: {last['day']} {L.workout_line(last)}" if last else ""),
                       DIM)
        else:
            days = {}
            for r in g["rows"]:
                days.setdefault(r["day"], []).append(L.workout_line(r))
            for d, ws in days.items():
                self._line(body, f"{d[5:]}  " + ", ".join(ws), size=13)
            if g["best"]:
                self._line(body, "Best: " + ", ".join(f"{k} {v:g} kg" for k, v in list(g["best"].items())[:4]), WARN, 12)


class MonitorPage:
    """Website monitor: every watch with its current value, last check and problems; Check now / Pause / Remove.
    New watches are made by voice or chat ('tell me when this drops below 400', 'watch news about...')."""

    def __init__(self, app, tab):
        from core import watcher
        self.app, self.w = app, watcher
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", pady=(0, 8))
        self.status = ctk.CTkLabel(top, text="", text_color=DIM, anchor="w", font=ctk.CTkFont(FONT, 12))
        self.status.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(top, text="Check all now", width=130, height=32, corner_radius=16, fg_color=ACCENT2,
                      text_color="#ffffff", command=lambda: self._check(None)).pack(side="right")
        ctk.CTkLabel(tab, text="Say: \"tell me when <page> drops below 400\" · \"watch news about Barcelona transfers\" · "
                     "\"let me know when 'sold out' disappears from <page>\"", text_color=DIM, anchor="w",
                     wraplength=900, justify="left", font=ctk.CTkFont(FONT, 12)).pack(fill="x", pady=(0, 6))
        self.body = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        self.body.pack(fill="both", expand=True)
        self.visible = False
        self.refresh()

    def _check(self, rule_id):
        self.status.configure(text="Checking...")

        def work():
            rs = [self.w.find(rule_id)] if rule_id else self.w.rules()
            notes = []
            for r in rs:
                if r:
                    notes += self.w.check(r)
            for n in notes:
                self.w.deliver(n)
            return notes
        _bg(self.app, work, lambda notes: (self.refresh(), self.status.configure(
            text=(f"{len(notes)} change(s) found" if notes else "No important changes"))))

    def _pause(self, r):
        self.w.set_enabled(r["id"], not r.get("enabled", True)); self.refresh()

    def _remove(self, r):
        from tkinter import messagebox
        if messagebox.askyesno("Stop watching", f"Stop watching '{r['name']}' and delete this watch?"):
            self.w.remove(r["id"]); self.refresh()

    def refresh(self):
        for ch in self.body.winfo_children():
            ch.destroy()
        rs = self.w.rules()
        bad = sum(1 for r in rs if (r.get("state") or {}).get("checked") and not r["state"].get("ok"))
        self.status.configure(text=f"{len(rs)} watch(es), {sum(r.get('enabled', True) for r in rs)} active"
                              + (f" · {bad} with a problem" if bad else "") + " · checked in the background")
        if not rs:
            ctk.CTkLabel(self.body, text="Nothing watched yet.", text_color=DIM).pack(anchor="w", padx=8, pady=8)
        icons = {"price": "🏷", "news": "📰", "page": "🌐", "text": "🔎"}
        for r in rs:
            st = r.get("state") or {}
            card = ctk.CTkFrame(self.body, fg_color=CARD, corner_radius=12, border_width=1,
                                border_color=(BAD if st.get("checked") and not st.get("ok") else LINE))
            card.pack(fill="x", pady=4, padx=2)
            left = ctk.CTkFrame(card, fg_color="transparent")
            left.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            ctk.CTkLabel(left, text=f"{icons.get(r['kind'], '•')}  {r['name']}" + ("   (paused)" if not r.get("enabled", True)
                                                                              else ""),
                         font=ctk.CTkFont(FONT, 15, "bold"), text_color=TEXT if r.get("enabled", True) else DIM,
                         anchor="w").pack(fill="x")
            ctk.CTkLabel(left, text=self.w.describe(r).split(" - ", 1)[1], text_color=DIM, anchor="w", justify="left",
                         wraplength=640, font=ctk.CTkFont(FONT, 12)).pack(fill="x")
            for when, note in (st.get("alerts") or [])[-2:][::-1]:
                ctk.CTkLabel(left, text=f"{when[5:16].replace('T', ' ')}  {note}", text_color=WARN, anchor="w",
                             justify="left", wraplength=640, font=ctk.CTkFont(FONT, 12)).pack(fill="x")
            btns = ctk.CTkFrame(card, fg_color="transparent")
            btns.pack(side="right", padx=10)
            for text, fn in (("Check", lambda r=r: self._check(r["id"])),
                             ("Resume" if not r.get("enabled", True) else "Pause", lambda r=r: self._pause(r)),
                             ("Remove", lambda r=r: self._remove(r))):
                ctk.CTkButton(btns, text=text, width=78, height=28, corner_radius=14, fg_color=PANEL2, text_color=TEXT,
                              hover_color=LINE, command=fn).pack(side="left", padx=2)


class WakeTrainer:
    """Records his 'Hey Jarvis' and a few other sentences, checks each one, trains and tests the personal wake word.
    Jarvis stops listening while it records (so he does not answer the recordings)."""
    HOW = ["normally", "normally, again", "a little faster", "a little slower", "a bit quieter", "from a step back",
           "like you would across the room", "normally, one more time"]

    def __init__(self, app):
        from core import voiceprint
        self.app, self.vp = app, voiceprint
        self.steps = [(True, "Hey Jarvis", h) for h in self.HOW] + [(False, s, "") for s in voiceprint.PROMPTS_NEG[:7]]
        self.i, self.busy = 0, False
        self.win = w = ctk.CTkToplevel(app)
        w.title("Train my wake word"); w.geometry("560x430"); w.grab_set()
        p, n = voiceprint.clips()
        intro = ("Jarvis learns how YOU say 'Hey Jarvis' (about 2 minutes: 8 short takes, then 7 other sentences). "
                 "Everything stays on this PC. Use the microphone and room you normally use; speak after the beep.")
        if p or n:
            intro += f"\nYou already have {len(p)} + {len(n)} recordings: new ones are added to them."
        ctk.CTkLabel(w, text=intro, wraplength=520, justify="left", text_color=TEXT).pack(padx=18, pady=(16, 8), anchor="w")
        self.step_lbl = ctk.CTkLabel(w, text="", text_color=DIM)
        self.step_lbl.pack(pady=(6, 0))
        self.say_lbl = ctk.CTkLabel(w, text="", font=ctk.CTkFont(theme.title_font_name(), 26), text_color=ACCENT,
                                    wraplength=520)
        self.say_lbl.pack(pady=(4, 2))
        self.how_lbl = ctk.CTkLabel(w, text="", text_color=DIM)
        self.how_lbl.pack()
        self.result = ctk.CTkLabel(w, text="", wraplength=520, text_color=TEXT)
        self.result.pack(pady=10)
        self.bar = ctk.CTkProgressBar(w, progress_color=VIOLET); self.bar.pack(fill="x", padx=30); self.bar.set(0)
        row = ctk.CTkFrame(w, fg_color="transparent"); row.pack(pady=14)
        self.rec_btn = ctk.CTkButton(row, text="● Record", width=140, fg_color=ACCENT2, text_color="#ffffff",
                                     command=self.record)
        self.rec_btn.pack(side="left", padx=6)
        self.skip_btn = ctk.CTkButton(row, text="Skip", width=80, fg_color=PANEL2, text_color=TEXT, command=self.next)
        self.skip_btn.pack(side="left", padx=6)
        self.train_btn = ctk.CTkButton(row, text="Train and test", width=140, fg_color=PANEL2, text_color=TEXT,
                                       command=self.train)
        self.train_btn.pack(side="left", padx=6)
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.show()

    def show(self):
        if self.i >= len(self.steps):
            self.step_lbl.configure(text="All recorded.")
            self.say_lbl.configure(text="Press 'Train and test'"); self.how_lbl.configure(text="")
            self.rec_btn.configure(state="disabled"); self.skip_btn.configure(state="disabled")
            return
        wake, text, how = self.steps[self.i]
        self.step_lbl.configure(text=f"Take {self.i + 1} of {len(self.steps)} · " +
                                ("say the wake word" if wake else "say this sentence (NOT the wake word)"))
        self.say_lbl.configure(text=text); self.how_lbl.configure(text=how)
        self.bar.set(self.i / len(self.steps))

    def record(self):
        if self.busy:
            return
        from core import voice
        self.busy = True
        self.rec_btn.configure(state="disabled")
        self.result.configure(text="Listen for the beep...", text_color=DIM)
        wake, text, _ = self.steps[self.i]
        was_muted = voice.muted

        def work():
            import winsound
            voice.muted = True                      # Jarvis does not listen to the recordings
            try:
                time.sleep(0.3)
                winsound.Beep(880, 140)
                a = self.vp.record(2.8 if wake else 3.8)
                ok, why, trimmed = self.vp.quality(a, wake=wake)
                if ok:
                    self.vp.save_clip(trimmed, wake=wake)
                return ok, why
            finally:
                voice.muted = was_muted

        def done(r):
            self.busy = False
            self.rec_btn.configure(state="normal")
            if isinstance(r, Exception):
                self.result.configure(text=f"The microphone could not record: {r}", text_color=BAD); return
            ok, why = r
            if ok:
                self.result.configure(text="✓ Good.", text_color=GOOD); self.next()
            else:
                self.result.configure(text=f"Again please: {why}.", text_color=WARN)
        _bg(self.app, work, done)

    def next(self):
        self.i += 1
        self.show()

    def train(self):
        if self.busy:
            return
        self.busy = True
        self.result.configure(text="Training and testing on this PC (about 20 seconds)...", text_color=DIM)

        def done(r):
            self.busy = False
            if isinstance(r, Exception):
                self.result.configure(text=str(r), text_color=WARN); return
            from core import config, voice, wakeword
            wakeword.unload()                            # the listening thread takes the new voice at once
            only = " Other people's 'Hey Jarvis' is ignored (you can change that in Settings)." if config.get("audio.personal_wake_word", False) else ""
            self.result.configure(text=f"Done. In its test it heard {r['heard']:.0%} of your 'Hey Jarvis' and wrongly "
                                       f"accepted {r['false']:.0%} of the other sentences.{only}",
                                  text_color=GOOD)
            self.try_it()
            try:
                self.app.voice_note.configure(text=self.app._voice_status())
            except Exception:
                pass
        _bg(self.app, lambda: self.vp.train(), done)

    def try_it(self):
        """The real proof: he says it once more, and the part that really listens must hear it."""
        from core import voice, wakeword
        mode = voice.listen_mode()
        why = ("Your microphone is off: switch it on with the button at the top." if voice.muted or not voice.microphone_open else
               "To use it, set Microphone to 'wake_word' in Settings." if mode != "wake_word" else "")
        self.step_lbl.configure(text="Last step")
        self.how_lbl.configure(text=why or "I am listening for 20 seconds")
        self.say_lbl.configure(text="Trained" if why else "Now say: Hey Jarvis")
        if why:
            return
        since = time.time()

        def look():
            if not self.win.winfo_exists():
                return
            if wakeword.heard_between(since, time.time() + 1):
                self.say_lbl.configure(text="✓ I heard you")
                self.how_lbl.configure(text="It works. You can close this window.")
            elif time.time() - since > 20:
                self.say_lbl.configure(text="I did not hear it")
                self.how_lbl.configure(text="Set Microphone to 'always' in Settings: then he finds his name in your words, with any accent.")
            else:
                self.win.after(250, look)
        look()

    def close(self):
        if not self.busy:
            self.win.destroy()
