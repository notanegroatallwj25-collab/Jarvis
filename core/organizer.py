"""Folder organizer: scan, plan with a preview, apply with a journal, undo. Also natural-language file search.

Safety:
- plan() only reads. Nothing changes until apply() is called (after his approval or his click on Confirm).
- Files are only MOVED or RENAMED inside the same folder tree; nothing is ever deleted or overwritten.
  Duplicates go to a 'Duplicates' folder. Deleting them is a separate step (Recycle Bin, needs "yes confirm").
- Every move is written to a journal BEFORE it happens (data\\organizer\\runs\\<id>.json), so undo() can put
  everything back, even after a crash. With organizer.backup_copies: true, files are also copied first.
- Only folders in allowed_folders (config.yaml) can be organized."""
import datetime, hashlib, json, os, re, shutil, sqlite3, threading, time
from contextlib import closing
from core import config, permissions
from core.config import ROOT
from core.logger import log_action

BASE = os.path.join(ROOT, "data", "organizer")
PLANS, RUNS, BACKUP = (os.path.join(BASE, d) for d in ("plans", "runs", "backup"))
INDEX = os.path.join(BASE, "file_index.db")
_lock = threading.Lock()

TYPES = {
    "Documents": "pdf doc docx odt rtf txt md tex epub",
    "Spreadsheets": "xls xlsx xlsm ods csv tsv",
    "Presentations": "ppt pptx odp key",
    "Images": "jpg jpeg png gif bmp webp heic heif tif tiff svg ico raw cr2 nef",
    "Videos": "mp4 mkv mov avi wmv webm flv m4v 3gp",
    "Music": "mp3 wav flac m4a aac ogg wma opus mid midi",
    "Archives": "zip rar 7z tar gz bz2 xz iso",
    "Installers": "exe msi msix msixbundle appx appxbundle",
    "Code": "py js ts jsx tsx html css json xml yaml yml java c cpp h cs go rs php rb sh ps1 bat ipynb sql",
    "3D models": "fbx obj glb gltf blend stl 3mf dae",
    "Fonts": "ttf otf woff woff2",
    "Torrents": "torrent",
}
EXT = {e: cat for cat, exts in TYPES.items() for e in exts.split()}
SKIP_EXT = {"lnk", "url", "ini", "tmp", "crdownload", "part", "partial", "download", "!ut", "lock"}
SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
DUP_DIR = "Duplicates"


def category(name):
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    cat = EXT.get(ext, "Other")
    if cat == "Images" and re.match(r"(?i)(screenshot|screen shot|capture|snip)", name):
        return "Images/Screenshots"
    return cat


def _allowed(path):
    if not permissions.path_allowed(path):
        raise PermissionError(f"{path} is outside the allowed folders in config.yaml")


def _sha(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        read = 0
        while chunk := f.read(1 << 20):
            h.update(chunk)
            read += len(chunk)
            if limit and read >= limit:
                break
    return h.hexdigest()


def find_duplicates(files):
    """files: [(path, size)] -> list of groups of identical files (same size, same content). Fast: only files with
    the same size are read, first 1 MB, then completely."""
    by_size = {}
    for p, size in files:
        if size > 0:
            by_size.setdefault(size, []).append(p)
    groups = []
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        quick = {}
        for p in paths:
            try:
                quick.setdefault(_sha(p, 1 << 20), []).append(p)
            except OSError:
                pass
        for same in quick.values():
            if len(same) < 2:
                continue
            full = {}
            for p in same:
                try:
                    full.setdefault(_sha(p) if size > (1 << 20) else "x", []).append(p)
                except OSError:
                    pass
            groups += [g for g in full.values() if len(g) > 1]
    return groups


COPY_MARK = re.compile(r"(?i)(\s*\(\d{1,3}\)|\s*-\s*copy(\s*\(\d+\))?|\s+copy)$")


def clean_name(name):
    """A tidier name, or the same name. Only safe, obvious changes."""
    stem, ext = os.path.splitext(name)
    new = stem
    m = re.fullmatch(r"(?i)(IMG|VID|PXL|DSC|MVIMG)[_-]?(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})\w*", stem)
    if m:
        kind = "Video" if m.group(1).upper() == "VID" or ext.lower() in (".mp4", ".mov") else "Photo"
        new = f"{kind} {m.group(2)}-{m.group(3)}-{m.group(4)} {m.group(5)}.{m.group(6)}.{m.group(7)}"
    new = COPY_MARK.sub("", new).strip() or stem
    new = re.sub(r"\s{2,}", " ", new)
    return new + ext.lower() if new != stem or ext != ext.lower() else name


def _free_name(folder, name, taken):
    stem, ext = os.path.splitext(name)
    cand, i = name, 2
    while os.path.exists(os.path.join(folder, cand)) or os.path.join(folder, cand).lower() in taken:
        cand = f"{stem} ({i}){ext}"; i += 1
    return cand


def plan(folder, rename=True, duplicates=True, old_days=None):
    """Read-only. Builds a plan (saved as data\\organizer\\plans\\<id>.json) and returns it."""
    folder = os.path.abspath(folder)
    _allowed(folder)
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"folder not found: {folder}")
    old_days = int(old_days or config.get("organizer.old_days", 365))
    entries = []
    for e in os.scandir(folder):
        if not e.is_file(follow_symlinks=False):
            continue
        n = e.name
        ext = os.path.splitext(n)[1].lower().lstrip(".")
        if n.lower() in SKIP_NAMES or ext in SKIP_EXT or n.startswith("~$") or n.startswith("."):
            continue
        st = e.stat()
        entries.append({"path": e.path, "name": n, "size": st.st_size, "mtime": st.st_mtime})
    groups = find_duplicates([(x["path"], x["size"]) for x in entries]) if duplicates else []
    dup_of = {}
    for g in groups:
        keep = sorted(g, key=lambda p: (len(os.path.basename(p)), os.path.getmtime(p)))[0]
        for p in g:
            if p != keep:
                dup_of[p] = keep
    actions, taken, counts = [], set(), {}
    now = time.time()
    for x in sorted(entries, key=lambda x: x["name"].lower()):
        if x["path"] in dup_of:
            sub, reason = DUP_DIR, f"same content as {os.path.basename(dup_of[x['path']])}"
        else:
            sub, reason = category(x["name"]), ""
        target_dir = os.path.join(folder, *sub.split("/"))
        new_name = clean_name(x["name"]) if rename and sub != DUP_DIR else x["name"]
        new_name = _free_name(target_dir, new_name, taken)
        dst = os.path.join(target_dir, new_name)
        taken.add(dst.lower())
        counts[sub] = counts.get(sub, 0) + 1
        actions.append({"src": x["path"], "dst": dst, "size": x["size"], "mtime": x["mtime"], "group": sub,
                        "renamed": new_name != x["name"], "reason": reason})
    old = [x for x in entries if now - x["mtime"] > old_days * 86400]
    stale_installers = [x for x in entries if category(x["name"]) == "Installers" and now - x["mtime"] > 30 * 86400]
    wasted = sum(os.path.getsize(p) for p in dup_of if os.path.exists(p))
    pid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 2
    while os.path.exists(os.path.join(PLANS, pid + ".json")):       # two plans in the same second
        pid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{n}"; n += 1
    p = {"id": pid, "folder": folder, "created": datetime.datetime.now().isoformat(timespec="seconds"),
         "actions": actions, "counts": counts, "duplicates": len(dup_of), "duplicate_bytes": wasted,
         "old": [x["name"] for x in old][:50], "old_days": old_days,
         "stale_installers": [x["name"] for x in stale_installers][:50], "status": "planned"}
    os.makedirs(PLANS, exist_ok=True)
    _write(os.path.join(PLANS, pid + ".json"), p)
    return p


def _mb(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB" if n >= 1e5 else f"{n / 1e3:.0f} KB"


def preview(p, lines=25):
    """The plan in words, for the screen and for him to approve."""
    if not p["actions"]:
        return f"{p['folder']}: nothing to organize (no loose files)."
    out = [f"Plan #{p['id']} for {p['folder']}: move {len(p['actions'])} files into folders"
           + (f", {sum(a['renamed'] for a in p['actions'])} get a tidier name" if any(a['renamed'] for a in p['actions']) else "") + "."]
    out.append("New layout: " + ", ".join(f"{g} ({n})" for g, n in sorted(p["counts"].items(), key=lambda x: -x[1])))
    if p["duplicates"]:
        out.append(f"Duplicates: {p['duplicates']} copies ({_mb(p['duplicate_bytes'])}) go to the '{DUP_DIR}' folder. "
                   "Nothing is deleted.")
    if p["stale_installers"]:
        out.append(f"Installers older than 30 days (probably not needed any more): {', '.join(p['stale_installers'][:8])}")
    if p["old"]:
        out.append(f"Not changed for over {p['old_days']} days: {len(p['old'])} files, e.g. {', '.join(p['old'][:5])}")
    out.append("Examples:")
    for a in p["actions"][:lines]:
        rel = os.path.relpath(a["dst"], p["folder"])
        out.append(f"  {os.path.basename(a['src'])}  ->  {rel}" + (f"   ({a['reason']})" if a["reason"] else ""))
    if len(p["actions"]) > lines:
        out.append(f"  ... and {len(p['actions']) - lines} more")
    out.append("Nothing changes until you confirm. Everything can be undone.")
    return "\n".join(out)


def load_plan(pid=None):
    os.makedirs(PLANS, exist_ok=True)
    if pid in (None, "", "last", "latest"):
        names = sorted(os.listdir(PLANS))
        if not names:
            raise FileNotFoundError("There is no plan yet. Make one first.")
        pid = names[-1][:-5]
    path = os.path.join(PLANS, f"{pid}.json")
    if not os.path.exists(path):
        raise FileNotFoundError(f"There is no plan #{pid}.")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    __import__('core.tasks', fromlist=['x']).replace_retry(tmp, path)


def apply(pid=None, progress=None):
    """Carry out a plan. Returns a summary. Files changed since the plan was made are skipped."""
    with _lock:
        p = load_plan(pid)
        if p.get("status") == "applied":
            raise RuntimeError(f"Plan #{p['id']} was already carried out. Undo it, or make a new plan.")
        _allowed(p["folder"])
        backup = bool(config.get("organizer.backup_copies", False))
        run = {"id": p["id"], "folder": p["folder"], "started": datetime.datetime.now().isoformat(timespec="seconds"),
               "status": "running", "moves": [], "made_dirs": [], "skipped": [], "backup": None}
        run_path = os.path.join(RUNS, p["id"] + ".json")
        if backup:
            run["backup"] = os.path.join(BACKUP, p["id"])
        _write(run_path, run)
        for i, a in enumerate(p["actions"]):
            src, dst = a["src"], a["dst"]
            try:
                st = os.stat(src)
            except FileNotFoundError:
                run["skipped"].append([src, "no longer there"]); continue
            if st.st_size != a["size"] or abs(st.st_mtime - a["mtime"]) > 0.01:
                run["skipped"].append([src, "changed since the plan"]); continue
            _allowed(dst)
            d = os.path.dirname(dst)
            if not os.path.isdir(d):
                os.makedirs(d)
                run["made_dirs"].append(d)
            if os.path.exists(dst):                      # never overwrite
                dst = os.path.join(d, _free_name(d, os.path.basename(dst), set()))
            if backup:
                os.makedirs(run["backup"], exist_ok=True)
                shutil.copy2(src, os.path.join(run["backup"], f"{i:05d}_" + os.path.basename(src)))
            run["moves"].append([src, dst, "pending"])
            _write(run_path, run)                        # journal first, then the move
            try:
                shutil.move(src, dst)
                run["moves"][-1][2] = "done"
            except OSError as e:
                run["moves"][-1][2] = "failed"
                run["skipped"].append([src, f"could not move: {e.strerror or e}"])
            if progress and i % 20 == 0:
                progress(i + 1, len(p["actions"]))
        run["status"] = "applied"
        run["finished"] = datetime.datetime.now().isoformat(timespec="seconds")
        _write(run_path, run)
        p["status"] = "applied"
        _write(os.path.join(PLANS, p["id"] + ".json"), p)
        done = sum(1 for m in run["moves"] if m[2] == "done")
        log_action("ORGANIZE", f"{p['folder']}: moved {done}, skipped {len(run['skipped'])} (run {p['id']})")
        text = f"Organized {p['folder']}: moved {done} files."
        if run["skipped"]:
            text += f" Skipped {len(run['skipped'])} (" + "; ".join(f"{os.path.basename(s)}: {why}" for s, why in run["skipped"][:4]) + ")."
        return text + f" Say 'undo the organizing' to put everything back (run #{p['id']})."


def load_run(rid=None):
    os.makedirs(RUNS, exist_ok=True)
    names = sorted(n for n in os.listdir(RUNS) if n.endswith(".json"))
    if rid in (None, "", "last", "latest"):
        cands = []
        for n in reversed(names):
            with open(os.path.join(RUNS, n), encoding="utf-8") as f:
                r = json.load(f)
            if r["status"] in ("applied", "running"):
                return r
            cands.append(r)
        raise FileNotFoundError("There is nothing to undo.")
    path = os.path.join(RUNS, f"{rid}.json")
    if not os.path.exists(path):
        raise FileNotFoundError(f"There is no run #{rid}.")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def undo(rid=None):
    """Put every moved file back where it was. Returns a summary."""
    with _lock:
        r = load_run(rid)
        if r["status"] == "undone":
            raise RuntimeError(f"Run #{r['id']} was already undone.")
        back, problems = 0, []
        for src, dst, state in reversed(r["moves"]):
            if state == "failed":
                continue
            if not os.path.exists(dst):
                if state == "pending" and os.path.exists(src):
                    continue                              # the move never happened (crash)
                problems.append(f"{os.path.basename(dst)} is gone (moved or deleted after organizing)"); continue
            target = src
            if os.path.exists(target):
                d = os.path.dirname(src)
                target = os.path.join(d, _free_name(d, os.path.basename(src), set()))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(dst, target)
            back += 1
        for d in sorted(r["made_dirs"], key=len, reverse=True):
            try:
                os.rmdir(d)                               # only if empty
            except OSError:
                pass
        r["status"] = "undone"
        r["undone"] = datetime.datetime.now().isoformat(timespec="seconds")
        _write(os.path.join(RUNS, r["id"] + ".json"), r)
        try:
            p = load_plan(r["id"]); p["status"] = "undone"; _write(os.path.join(PLANS, p["id"] + ".json"), p)
        except FileNotFoundError:
            pass
        log_action("ORGANIZE_UNDO", f"{r['folder']}: put back {back} files (run {r['id']})")
        return f"Undone: put {back} files back in {r['folder']}." + (" Problems: " + "; ".join(problems[:4]) if problems else "")


def history(n=10):
    os.makedirs(RUNS, exist_ok=True)
    out = []
    for name in sorted(os.listdir(RUNS), reverse=True)[:n]:
        if name.endswith(".json"):
            with open(os.path.join(RUNS, name), encoding="utf-8") as f:
                r = json.load(f)
            out.append({"id": r["id"], "folder": r["folder"], "status": r["status"], "started": r["started"],
                        "moved": sum(1 for m in r["moves"] if m[2] == "done"), "skipped": len(r["skipped"])})
    return out


def duplicates_of_run(rid=None):
    r = load_run(rid) if rid else _last_applied()
    return [dst for src, dst, state in r["moves"]
            if state == "done" and os.path.basename(os.path.dirname(dst)) == DUP_DIR and os.path.exists(dst)]


def _last_applied():
    for h in history(50):
        if h["status"] == "applied":
            return load_run(h["id"])
    raise FileNotFoundError("No organizing run with duplicates.")


# ---------------------------------------------------------------- natural-language file search
TIME_WORDS = [(r"\btoday\b|اليوم", 1), (r"\byesterday\b|مبارح|أمس", 2), (r"\b(this|last|past) week\b|الأسبوع", 8),
              (r"\b(this|last|past) month\b|الشهر", 32), (r"\b(this|last|past) year\b|السنة", 370),
              (r"\b(recent|recently|new|latest)\b", 14)]
KIND_WORDS = {"Documents": r"\b(pdf|document|doc|docx|word|text|report|essay|homework|letter|cv|resume|book)s?\b",
              "Spreadsheets": r"\b(spreadsheet|excel|xlsx|sheet|csv|table|budget)s?\b",
              "Presentations": r"\b(presentation|powerpoint|slides?|pptx)\b",
              "Images": r"\b(photo|picture|image|pic|png|jpg|screenshot|wallpaper)s?\b|صور",
              "Videos": r"\b(video|movie|film|clip|recording|mp4)s?\b|فيديو",
              "Music": r"\b(song|music|audio|mp3|track)s?\b|أغاني|اغنية",
              "Archives": r"\b(zip|rar|archive|compressed)s?\b",
              "Installers": r"\b(installer|setup|exe|program)s?\b",
              "Code": r"\b(code|script|python|javascript|source)s?\b",
              "3D models": r"\b(3d|model|fbx|blend|obj)s?\b"}


def _index_db():
    os.makedirs(BASE, exist_ok=True)
    c = sqlite3.connect(INDEX, timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime REAL, vec BLOB)")
    return c


def _name_text(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    parent = os.path.basename(os.path.dirname(path))
    return re.sub(r"[_\-.]+", " ", f"{stem} ({parent})")


SKIP_DIRS = {"node_modules", "__pycache__", ".git", "Library", "AppData", "venv", ".venv", "site-packages", "Lib",
             "tcl", "Cache", "cache", "Temp", "$RECYCLE.BIN", "System Volume Information"}


NOISE_EXT = {".dll", ".pdb", ".sys", ".mui", ".cat", ".manifest", ".resources", ".lib", ".pyc", ".map", ".deps",
             ".runtimeconfig", ".blend1", ".tmp", ".log", ".dat", ".db-journal", ".lnk"}


def _roots():
    jarvis = os.path.abspath(ROOT).lower()
    return [r for r in config.get("allowed_folders", []) if os.path.isdir(r) and not os.path.abspath(r).lower().startswith(jarvis)]


def _walk(roots=None, max_files=None):
    """(path, stat) of his files: allowed folders, without Jarvis's own folders, program libraries or repeats."""
    max_files = max_files or int(config.get("organizer.search_max_files", 40000))
    seen, count = set(), 0
    for root in roots or _roots():
        for dirpath, dirs, files in os.walk(root):
            real = os.path.realpath(dirpath).lower()
            if real in seen:                          # 'My Videos' junctions, OneDrive copies of the same folder
                dirs[:] = []; continue
            seen.add(real)
            dirs[:] = [d for d in dirs if not d.startswith((".", "$")) and d not in SKIP_DIRS]
            for n in files:
                if n.lower() in SKIP_NAMES or n.startswith("~$") or os.path.splitext(n)[1].lower() in NOISE_EXT:
                    continue
                p = os.path.join(dirpath, n)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                yield p, st
                count += 1
                if count >= max_files:
                    return


def warm_index():
    """Give his file names meaning-vectors in the background (once), so the first search is fast."""
    from core import memory, background
    if background.is_paused() or memory._load() is None:
        return
    with closing(_index_db()) as c:
        known = {r[0]: r[1] for r in c.execute("SELECT path, mtime FROM files")}
        todo = [(p, st.st_mtime) for p, st in _walk() if abs(known.get(p, -9) - st.st_mtime) > 1]
        for i in range(0, len(todo), 128):
            part = todo[i:i + 128]
            vecs = memory.embed_many([_name_text(p) for p, _ in part])
            c.executemany("INSERT OR REPLACE INTO files VALUES (?,?,?)", [(p, m, memory._blob(v)) for (p, m), v in zip(part, vecs)])
            c.commit()
            time.sleep(0.2)                           # gentle: he is using the PC


def search(query, roots=None, k=10, max_files=None):
    """Files that match a plain-language description: kind, time and meaning of the name."""
    from core import memory
    q = query.lower()
    kinds = [c for c, rx in KIND_WORDS.items() if re.search(rx, q)]
    days = next((d for rx, d in TIME_WORDS if re.search(rx, q)), None)
    exts = set(re.findall(r"\b(pdf|docx?|xlsx?|pptx?|csv|txt|png|jpe?g|gif|mp4|mkv|mov|mp3|wav|zip|rar|exe|py|fbx)\b", q))
    exts |= {"jpg", "jpeg"} if exts & {"jpg", "jpeg"} else set()
    cands, now = [], time.time()
    for p, st in _walk(roots, max_files):
        n = os.path.basename(p)
        if exts and os.path.splitext(n)[1].lower().lstrip(".") not in exts:
            continue
        if kinds and not exts and category(n).split("/")[0] not in kinds:
            continue
        if days and now - st.st_mtime > days * 86400:
            continue
        cands.append((p, st.st_mtime, st.st_size))
    if not cands:
        return []
    words = re.sub("|".join(list(KIND_WORDS.values()) + [rx for rx, _ in TIME_WORDS]), " ", q)
    words = re.sub(r"\b(pdf|docx?|xlsx?|pptx?|csv|txt|png|jpe?g|gif|mp4|mkv|mov|mp3|wav|zip|rar|exe|py|fbx)\b", " ", words)
    words = re.sub(r"\b(find|my|the|a|an|file|files|from|that|about|with|where|is|show|me|search|for|open|i|named|called)\b",
                   " ", words).strip()
    if not words:                                         # only kind/time given: newest first
        cands.sort(key=lambda c: -c[1])
        return [{"path": p, "modified": datetime.datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M"), "size": _mb(s),
                 "score": 1.0} for p, m, s in cands[:k]]
    qv = memory.embed(words)
    scored = []
    if qv is not None:
        with closing(_index_db()) as c:
            known = {r[0]: (r[1], r[2]) for r in c.execute("SELECT path, mtime, vec FROM files")}
            todo = [(p, m) for p, m, s in cands if p not in known or abs(known[p][0] - m) > 1]
            for i in range(0, len(todo), 256):
                part = todo[i:i + 256]
                vecs = memory.embed_many([_name_text(p) for p, _ in part])
                c.executemany("INSERT OR REPLACE INTO files VALUES (?,?,?)",
                              [(p, m, memory._blob(v)) for (p, m), v in zip(part, vecs)])
                for (p, m), v in zip(part, vecs):
                    known[p] = (m, memory._blob(v))
            c.commit()
        for p, m, s in cands:
            v = memory._vec(known[p][1])
            kw = memory._keyword_score(words, _name_text(p))
            sem = float(qv @ v)
            if kw > 0 or sem >= float(config.get("organizer.min_score", 0.45)):    # weak meaning alone is not enough
                scored.append((sem + 0.3 * kw, p, m, s))
    else:
        for p, m, s in cands:
            kw = memory._keyword_score(words, _name_text(p))
            if kw > 0:
                scored.append((kw, p, m, s))
    scored.sort(key=lambda x: -x[0])
    return [{"path": p, "modified": datetime.datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M"), "size": _mb(s),
             "score": round(sc, 2)} for sc, p, m, s in scored[:k]]
