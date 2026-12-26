"""Encrypted keys: API keys and the phone PIN, kept ENCRYPTED with Windows DPAPI in data\\vault.dpapi.

Only your Windows account on this PC can decrypt it (the same protection as the Google login token). After the
move, .env keeps only the names:  GEMINI_API_KEY=@vault . To change a key, write the new value over @vault in .env
and start Jarvis: it is encrypted and replaced by @vault again by itself.

    python jarvis.py --encrypt-keys    move the keys from .env into the vault (asks nothing: you ran it)
    python jarvis.py --decrypt-keys    put them back into .env as plain text (undo)
    python jarvis.py --key-status      which keys are encrypted (names only, never the values)

Also here: redact() hides any key value in text before it is logged, and child programs Jarvis starts
(PowerShell, apps, the Minecraft bot) get an environment WITHOUT the keys."""
import datetime, json, os, re, subprocess, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (config imports this file: no import back)

VAULT = os.path.join(ROOT, "data", "vault.dpapi")
ENV = os.path.join(ROOT, ".env")
MARK = "@vault"
_ENTROPY = b"jarvis-vault-v1"          # an extra secret mixed into the encryption (not a password)
SECRET_NAME = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASS|PIN|ACCOUNT_ID|CREDENTIAL)")
_lock = threading.Lock()
_known = set()                         # names of the secrets loaded (for child environments and redaction)
_values = []                           # their values, longest first (for redaction)


# ---------------------------------------------------------------- DPAPI
def _protect(data: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptProtectData(data, "jarvis-keys", _ENTROPY, None, None, 0x1)   # UI_FORBIDDEN


def _unprotect(blob: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptUnprotectData(blob, _ENTROPY, None, None, 0x1)[1]


def exists(path=None):
    return os.path.isfile(path or VAULT)


def read(path=None):
    """{name: value} from the vault ({} when there is none). Raises if it cannot be decrypted."""
    path = path or VAULT
    if not os.path.isfile(path):
        return {}
    with open(path, "rb") as f:
        return json.loads(_unprotect(f.read()).decode("utf-8"))


def write(values, path=None):
    """Saves safely: written to a new file, checked by decrypting it again, then swapped in."""
    path = path or VAULT
    os.makedirs(os.path.dirname(path), exist_ok=True)
    blob = _protect(json.dumps(values, ensure_ascii=False).encode("utf-8"))
    tmp = path + ".new"
    with open(tmp, "wb") as f:
        f.write(blob)
        f.flush(); os.fsync(f.fileno())       # really on the disk before the old one is replaced (a power cut left an empty file otherwise)
    with open(tmp, "rb") as f:
        if json.loads(_unprotect(f.read()).decode("utf-8")) != values:
            os.remove(tmp)
            raise RuntimeError("the encrypted keys did not read back the same; nothing was changed")
    os.replace(tmp, path)


def set_secret(name, value, path=None):
    with _lock:
        v = read(path)
        v[name] = value
        write(v, path)
    remember(name, value)


def delete_secrets(names, path=None, env_path=None):
    """Forget these secrets: out of the vault and out of .env."""
    path, env_path = path or VAULT, env_path or ENV
    with _lock:
        if exists(path):
            v = read(path)
            if set(v) & set(names):
                write({k: x for k, x in v.items() if k not in names}, path)
    if os.path.isfile(env_path):
        with open(env_path, encoding="utf-8-sig") as f:
            there = {k for _, k, v in parse_env(f.read()) if k in names and v}
        if there:
            _rewrite_env(env_path, {k: "" for k in there})


# ---------------------------------------------------------------- .env
def parse_env(text):
    """[(line, name or None, value or None)] keeping comments and blank lines."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            out.append((line, k.strip(), v.strip().strip('"').strip("'")))
        else:
            out.append((line, None, None))
    return out


def is_secret(name):
    return bool(SECRET_NAME.search(name or ""))


def load(env_path=None, vault_path=None):
    """At start: vault keys into os.environ, then plain .env values. A plain secret in .env while the vault is on
    (he typed a new key) is encrypted at once and its line becomes NAME=@vault. Returns what happened."""
    env_path, vault_path = env_path or ENV, vault_path or VAULT
    report = {"vault": exists(vault_path), "loaded": 0, "moved": [], "error": None}
    stored = {}
    if report["vault"]:
        try:
            stored = read(vault_path)
        except Exception as e:                  # another Windows account, or a damaged file: say it, do not crash
            report["error"] = f"the encrypted keys could not be opened ({e.__class__.__name__})"
    for k, v in stored.items():
        os.environ[k] = v
        remember(k, v)
    report["loaded"] = len(stored)
    if not os.path.isfile(env_path):
        return report
    with open(env_path, encoding="utf-8-sig") as f:
        lines = parse_env(f.read())
    new = {}
    for _, k, v in lines:
        if k is None or v == MARK:
            continue
        os.environ[k] = v
        if is_secret(k) and v:
            remember(k, v)
            if report["vault"] and not report["error"]:
                new[k] = v
    if new:
        try:
            with _lock:
                merged = read(vault_path)
                merged.update(new)
                write(merged, vault_path)
            _rewrite_env(env_path, {k: MARK for k in new}, new)
            report["moved"] = sorted(new)
        except Exception as e:
            report["error"] = f"a new key could not be encrypted ({e}); it still works from .env"
    return report


def _rewrite_env(env_path, changes, only_if=None):
    """only_if: a line is changed only while it still has this value (a key he pastes in that same moment is not lost)."""
    with open(env_path, encoding="utf-8-sig") as f:
        lines = parse_env(f.read())
    out = []
    for line, k, v in lines:
        out.append(f"{k}={changes[k]}" if k in changes and (only_if is None or only_if.get(k) == v) else line)
    tmp = env_path + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, env_path)


def migrate(env_path=None, vault_path=None, backup_dir=None):
    """Moves every secret of .env into the vault. Before .env changes: the vault is written and read back, and an
    ENCRYPTED copy of the old .env is kept (data\\backups\\env-<time>.dpapi) so nothing can be lost."""
    env_path, vault_path = env_path or ENV, vault_path or VAULT
    backup_dir = backup_dir or os.path.join(os.path.dirname(vault_path), "backups")
    with open(env_path, encoding="utf-8-sig") as f:
        original = f.read()
    secrets_ = {k: v for _, k, v in parse_env(original) if k and is_secret(k) and v and v != MARK}
    if not secrets_:
        return {"moved": [], "backup": None}
    os.makedirs(backup_dir, exist_ok=True)
    backup = os.path.join(backup_dir, f"env-{datetime.datetime.now():%Y%m%d-%H%M%S}.dpapi")
    with open(backup, "wb") as f:
        f.write(_protect(original.encode("utf-8")))
    with open(backup, "rb") as f:
        if _unprotect(f.read()).decode("utf-8") != original:
            raise RuntimeError("the backup of .env did not read back the same; nothing was changed")
    with _lock:
        merged = read(vault_path) if exists(vault_path) else {}
        merged.update(secrets_)
        write(merged, vault_path)
    if any(read(vault_path).get(k) != v for k, v in secrets_.items()):
        raise RuntimeError("the vault check failed; .env was not changed")
    _rewrite_env(env_path, {k: MARK for k in secrets_}, secrets_)
    return {"moved": sorted(secrets_), "backup": backup}


def unmigrate(env_path=None, vault_path=None):
    """Undo: the values go back into .env as plain text and the vault file is removed."""
    env_path, vault_path = env_path or ENV, vault_path or VAULT
    stored = read(vault_path)
    with open(env_path, encoding="utf-8-sig") as f:
        names = {k for _, k, _ in parse_env(f.read()) if k}
    _rewrite_env(env_path, {k: v for k, v in stored.items() if k in names})
    missing = {k: v for k, v in stored.items() if k not in names}
    if missing:
        with open(env_path, "a", encoding="utf-8") as f:
            f.write("".join(f"{k}={v}\n" for k, v in missing.items()))
    os.remove(vault_path)
    return sorted(stored)


def restore_backup(backup_path, env_path=None):
    """Puts an encrypted .env copy back (keeps the current one as .env.before-restore, encrypted)."""
    env_path = env_path or ENV
    with open(backup_path, "rb") as f:
        text = _unprotect(f.read()).decode("utf-8")
    if os.path.isfile(env_path):
        with open(env_path, encoding="utf-8-sig") as f:
            cur = f.read()
        with open(backup_path.replace(".dpapi", "-before-restore.dpapi"), "wb") as f:
            f.write(_protect(cur.encode("utf-8")))
    with open(env_path + ".new", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(env_path + ".new", env_path)


def status(env_path=None, vault_path=None):
    """Names only: which secrets are encrypted, which are still plain text in .env."""
    env_path, vault_path = env_path or ENV, vault_path or VAULT
    broken = ""
    try:
        enc = sorted(read(vault_path)) if exists(vault_path) else []
    except Exception as e:                       # this is the command he is told to run when the vault cannot be opened
        enc, broken = [], f"{type(e).__name__}: {e}"
    plain = []
    if os.path.isfile(env_path):
        with open(env_path, encoding="utf-8-sig") as f:
            plain = sorted(k for _, k, v in parse_env(f.read()) if k and is_secret(k) and v and v != MARK)
    return {"encrypted": enc, "plain": plain, **({"broken": broken} if broken else {})}


# ---------------------------------------------------------------- never in logs, never in child programs
def remember(name, value):
    global _values
    _known.add(name)
    if value and len(value) >= 6 and value not in _values:
        _values = sorted(set(_values) | {value}, key=len, reverse=True)


def redact(text):
    """Any key value in the text becomes ••••(last 2). Cheap when there is nothing to hide."""
    if not _values or not isinstance(text, str):
        return text
    for v in _values:
        if v in text:
            text = text.replace(v, "••••" + v[-2:])
    return text


def child_env(base=None):
    """os.environ without the keys, for programs Jarvis starts."""
    env = dict(os.environ if base is None else base)
    for k in list(env):
        if k in _known or (is_secret(k) and k.upper() not in ("PATHEXT",)):
            env.pop(k, None)
    return env


_Popen = subprocess.Popen


class _GuardedPopen(_Popen):
    def __init__(self, *a, **k):
        if k.get("env") is None:
            k["env"] = child_env()
        super().__init__(*a, **k)


def guard_children():
    """From now on every subprocess Jarvis starts without its own env gets one without the keys."""
    subprocess.Popen = _GuardedPopen
