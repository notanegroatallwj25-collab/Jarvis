"""Automatic backups of his data and settings, and restoring them.

A backup is one zip in backup.folder (default data\\backups): the databases (memory, calendar/to-do/notes, my life,
undo history of the folder organizer), the small state files (prayer, football follows, monitor watches,
reminders, jobs), config.yaml, .env (names only after the key move) and the ENCRYPTED key vault. Not included:
caches (football, file index), the automation browser profile (your website logins: kept out on purpose), models.
Databases are copied with SQLite's own backup (safe while Jarvis uses them). Each file's SHA-256 is in the zip's
manifest.json and is checked before a restore. Old automatic backups beyond backup.keep are removed; a restore first
makes a "before-restore" backup of the current state, so a restore can itself be undone."""
import datetime, fnmatch, hashlib, io, json, os, re, shutil, sqlite3, tempfile, threading, time, zipfile
from contextlib import closing
from core import config
from core.config import ROOT

DATA = os.path.join(ROOT, "data")
INCLUDE = ["data/*.db", "data/*.json", "data/vault.dpapi", "data/mcp_logins.dpapi", "data/organizer/history/**", "data/organizer/*.json",
           "data/jobs/**", "data/plans/**", "config.yaml", ".env"]
EXCLUDE = ["data/football_cache.json", "data/organizer/file_index.db", "data/browser_profile/**", "data/backups/**",
           "data/*.new", "data/*.damaged-*", "data/*-journal", "data/*.db-*"]
_lock = threading.Lock()
_started = False


def folder():
    f = str(config.get("backup.folder", "") or "").strip()
    return os.path.abspath(os.path.expandvars(os.path.expanduser(f))) if f else os.path.join(DATA, "backups")


def _rel(p):
    return os.path.relpath(p, ROOT).replace("\\", "/")


def files(root=None):
    """The files a backup holds (relative paths)."""
    root = root or ROOT
    out = []
    for dirpath, dirs, names in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        if rel_dir.startswith((".git", "jarvis-env", "env", "runtime", "dist", ".venv", "models_local", "node_modules", "logs", "workspace")) \
                or "/browser_profile" in "/" + rel_dir or "/backups" in "/" + rel_dir:
            dirs[:] = []
            continue
        for n in names:
            rel = (n if rel_dir == "." else f"{rel_dir}/{n}")
            if any(fnmatch.fnmatch(rel, pat.replace("/**", "/*")) or (pat.endswith("/**") and rel.startswith(pat[:-2]))
                   for pat in INCLUDE) and not any(fnmatch.fnmatch(rel, pat.replace("/**", "/*")) or
                                                   (pat.endswith("/**") and rel.startswith(pat[:-2])) for pat in EXCLUDE):
                out.append(rel)
    return sorted(out)


def _sqlite_copy(src, dst):
    with closing(sqlite3.connect(src, timeout=15)) as a, closing(sqlite3.connect(dst)) as b:
        a.backup(b)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def make(kind="auto", root=None, dest=None):
    """Makes one backup now. Returns {'path', 'files', 'bytes'}."""
    root, dest = root or ROOT, dest or folder()
    os.makedirs(dest, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(dest, f"jarvis-{stamp}-{kind}.zip")
    manifest = {"made": datetime.datetime.now().isoformat(timespec="seconds"), "kind": kind, "files": {}}
    with _lock, tempfile.TemporaryDirectory() as tmp:
        tmpzip = path + ".part"
        with zipfile.ZipFile(tmpzip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for rel in files(root):
                src = os.path.join(root, rel)
                try:
                    if rel.endswith(".db"):
                        copy = os.path.join(tmp, re.sub(r"[\\/]", "_", rel))
                        _sqlite_copy(src, copy)
                        data = open(copy, "rb").read()
                    else:
                        data = open(src, "rb").read()
                except (OSError, sqlite3.Error) as e:
                    manifest.setdefault("skipped", {})[rel] = str(e)[:120]
                    continue
                z.writestr(rel, data)
                manifest["files"][rel] = {"sha256": _sha(data), "bytes": len(data)}
            z.writestr("manifest.json", json.dumps(manifest, indent=1))
        _verify(tmpzip)
        os.replace(tmpzip, path)
    skipped = manifest.get("skipped", {})
    if not skipped:                                        # an incomplete backup never pushes out a complete one
        prune(dest)
    _state_set(last_backup=time.time(), last_backup_path=path, last_backup_error="", last_backup_skipped=sorted(skipped))
    return {"path": path, "files": len(manifest["files"]), "bytes": os.path.getsize(path),
            "skipped": manifest.get("skipped", {})}


def _verify(path):
    """Every file in the zip matches its checksum. Returns the manifest."""
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise ValueError("the backup file is damaged")
        man = json.loads(z.read("manifest.json"))
        for rel, info in man["files"].items():
            if _sha(z.read(rel)) != info["sha256"]:
                raise ValueError(f"{rel} in the backup does not match its checksum")
    return man


def backups(dest=None):
    """Newest first: [{name, path, made, kind, files, bytes}]."""
    dest = dest or folder()
    out = []
    if not os.path.isdir(dest):
        return out
    for n in os.listdir(dest):
        m = re.match(r"jarvis-(\d{8}-\d{6})-([\w-]+)\.zip$", n)
        if m:
            p = os.path.join(dest, n)
            out.append({"name": n, "path": p, "kind": m.group(2), "bytes": os.path.getsize(p),
                        "made": datetime.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S")})
    return sorted(out, key=lambda b: b["made"], reverse=True)


def prune(dest=None):
    """Keeps the newest backup.keep automatic/manual backups and the newest 5 before-restore ones. Only Jarvis's own
    backup zips are ever removed (the name pattern), never anything else in the folder."""
    keep = max(3, int(config.get("backup.keep", 14)))
    removed = []
    for n in os.listdir(dest or folder()):                 # left over from a backup that was interrupted
        p = os.path.join(dest or folder(), n)
        if re.match(r"jarvis-\d{8}-\d{6}-[\w-]+\.zip\.part$", n) and time.time() - os.path.getmtime(p) > 86400:
            os.remove(p)
    for kinds, n in ((("auto", "manual"), keep), (("before-restore",), 5)):
        for b in [b for b in backups(dest) if b["kind"] in kinds][n:]:
            os.remove(b["path"])
            removed.append(b["name"])
    return removed


def find(ref, dest=None):
    bs = backups(dest)
    if not bs:
        return None
    ref = str(ref or "latest").strip().lower()
    if ref in ("latest", "last", "newest", ""):
        return bs[0]
    if ref in ("yesterday",):
        day = datetime.date.today() - datetime.timedelta(days=1)
        return next((b for b in bs if b["made"].date() == day), None)
    if ref.isdigit() and int(ref) <= len(bs):
        return bs[int(ref) - 1]
    return next((b for b in bs if ref in b["name"].lower()), None)


def contents(path):
    man = _verify(path)
    return sorted(man["files"])


def safe_name(rel):
    """A plain relative path that Windows takes literally (rules of NVIDIA NOCA's internal/vmtransfer/manifest.go; our own code)."""
    parts = str(rel).replace("\\", "/").split("/")
    return bool(rel) and len(str(rel)) <= 1024 and all(
        p not in ("", ".", "..") and p == p.rstrip(" .") and not re.search(r'[\x00-\x1f:*?"<>|]', p)
        and not re.fullmatch(r"(?i)(?:con|prn|aux|nul|conin\$|conout\$|com\d|lpt\d)", p.split(".")[0]) for p in parts)


def restore(path, only=None, root=None, dest=None):
    """Puts the backup's files back. only: a list of relative paths or words ('memory', 'config', 'life'...).
    First checks every checksum, then makes a 'before-restore' backup of what is there now."""
    root = root or ROOT
    man = _verify(path)
    names = sorted(man["files"])
    if only:
        words = [o.lower() for o in ([only] if isinstance(only, str) else only)]
        names = [n for n in names if any(w in n.lower() for w in words)]
        if not names:
            raise ValueError("that backup has nothing matching " + ", ".join(words))
    inside = os.path.realpath(root) + os.sep
    outside = [n for n in names if not safe_name(n) or not os.path.realpath(os.path.join(root, n)).startswith(inside)]
    if outside:                                            # a changed zip file could name a place outside Jarvis
        raise ValueError(f"that backup names a file outside Jarvis ({outside[0][:80]}): nothing was restored")
    safety = make("before-restore", root, dest)
    done = []
    try:
        _put_back(path, names, root, done)
    except Exception as e:                                 # half old, half new is worse than either: back to how it was
        back, undone = [], ""
        try:
            before = set(_verify(safety["path"])["files"])
            _put_back(safety["path"], [n for n in names[:len(done) + 1] if n in before], root, back)
        except Exception as e2:
            undone = f" Going back did not work completely either ({e2})."
        raise RuntimeError(f"the backup could not be put back ({e}). " + ("Everything is as it was before." if not undone else undone.strip())
                           + f" What was there before is also in {os.path.basename(safety['path'])}.") from e
    return {"restored": done, "safety": safety["path"]}


def _put_back(path, names, root, done):
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
        for rel in names:
            target = os.path.join(root, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            data = z.read(rel)
            if rel.endswith(".db") and os.path.exists(target):
                src = os.path.join(tmp, "restore.db")
                open(src, "wb").write(data)
                _sqlite_copy(src, target)                  # into the live database: works while Jarvis has it open
            else:
                part = target + ".restore"
                open(part, "wb").write(data)
                os.replace(part, target)
            done.append(rel)


# ---------------------------------------------------------------- state + schedule
STATE = os.path.join(DATA, "maintenance_state.json")


def state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {}


def _state_set(**kv):
    s = state()
    s.update(kv)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".new"
    json.dump(s, open(tmp, "w", encoding="utf-8"), indent=1)
    os.replace(tmp, STATE)


def due(now=None):
    now = now or time.time()
    return config.get("backup.enabled", True) and now - float(state().get("last_backup") or 0) >= \
        float(config.get("backup.every_hours", 24)) * 3600


def start():
    global _started
    if _started:
        return
    _started = True
    from core import health
    health._c_background.running_jarvis = True

    def loop():
        time.sleep(180)                        # after start-up has settled
        while True:
            try:
                if due():
                    make("auto")
            except Exception as e:
                _state_set(last_backup_error=str(e)[:200])
                from core import events, push
                events.notify("system", f"Sir, today's backup failed: {str(e)[:120]}.", title="Jarvis backup")
            try:
                from core import health
                if health.due():
                    health.run_daily()
            except Exception as e:
                print("   [health]", e)
            time.sleep(600)
    threading.Thread(target=loop, daemon=True, name="maintenance").start()
