"""Long-term memory in SQLite (data\\memory.db): facts about the user, conversations and earlier tasks.

Search is by MEANING, fully offline: a small multilingual embedding model (English + Arabic, about 220 MB,
fastembed / ONNX on the CPU, no Ollama) turns every text into a vector. "What computer do I prefer?" finds
"I like gaming laptops". If the model cannot load, search falls back to word matching, so nothing breaks.

Facts get a category and an importance score (1-5) automatically. Old databases are upgraded in place:
new columns are added and old rows are given vectors in the background."""
import datetime, json, os, re, sqlite3, threading, time
from contextlib import closing
from core import config
from core.config import ROOT

DB = os.path.join(ROOT, "data", "memory.db")
MODEL_DIR = os.path.join(ROOT, "models_local", "embed")
SENSITIVE = re.compile(r"(password|passwd|\bpwd\b|passcode|pass ?phrase|pin code|\bmy pin\b|\bpin (?:is|number)\b|cvv|cvc\b|credit card|card number|secret key|api key|private key|recovery (?:code|phrase|key)|seed phrase|"
                       r"(?:verification|security|login|log-in|one[- ]time|otp|2fa|whatsapp|sms) code|\botp\b|"
                       r"كلمة (?:ال)?(?:سر|مرور)|كلمه (?:ال)?(?:سر|مرور)|باسوو?رد|باسورد|الرقم السري|رقم سري|رمز (?:ال)?(?:تحقق|التحقق|دخول|الدخول)|رقم (?:ال)?بطاق[ةه]|"
                       r"(?<![\d+])\d(?:[ -]?\d){12,18}(?![\d])|"                                      # a card number, also '4111 1111 1111 1111'
                       r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}|\bAIza[\w-]{20,}|\bgh[pousr]_\w{20,}|\bgsk_\w{20,}|\bnvapi-[\w-]{20,}|\bxox[abp]-[\w-]{10,}|(?-i:\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}\b))", re.I)      # keys, IBAN
STOP = {"the", "a", "an", "is", "are", "my", "what", "do", "does", "you", "i", "to", "of", "and", "me", "it", "in",
        "on", "for", "about", "which", "who", "how", "kind", "know", "tell", "remember", "jarvis", "your", "am"}

_model, _model_lock, _model_failed = None, threading.Lock(), False
_np = None


def model_name():
    return config.get("memory.embed_model", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")


def _exec(sql, args=(), fetch=False):
    with closing(sqlite3.connect(DB, timeout=10)) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(sql, args)
        rows = [dict(r) for r in cur.fetchall()] if fetch else None
        last, count = cur.lastrowid, cur.rowcount
        c.commit()
    return rows if fetch else (last, count)


def _columns(table):
    return {r["name"] for r in _exec(f"PRAGMA table_info({table})", fetch=True)}


def init(background=True):
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    _exec("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, ts TEXT, role TEXT, text TEXT)")
    _exec("CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, ts TEXT, text TEXT, embedding TEXT)")
    _exec("CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, ts TEXT, request TEXT, result TEXT, tools TEXT)")
    # upgrade older databases in place (nothing is removed)
    for table, cols in (("facts", {"category": "TEXT", "importance": "INTEGER", "source": "TEXT", "vec": "BLOB",
                                   "vec_model": "TEXT", "used": "INTEGER DEFAULT 0"}),
                        ("messages", {"vec": "BLOB", "vec_model": "TEXT"}),
                        ("tasks", {"vec": "BLOB", "vec_model": "TEXT"})):
        have = _columns(table)
        for name, kind in cols.items():
            if name not in have:
                _exec(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    if background:
        threading.Thread(target=_backfill, daemon=True, name="memory-vectors").start()


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def looks_sensitive(text):
    return bool(SENSITIVE.search(text or ""))


# ---------------------------------------------------------------- embeddings (meaning-based search)
def _load():
    """Load the embedding model once. Returns it, or None (then word matching is used)."""
    global _model, _model_failed, _np
    if _model is not None or _model_failed:
        return _model
    with _model_lock:
        if _model is None and not _model_failed:
            try:
                import numpy
                from fastembed import TextEmbedding
                os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
                _np = numpy
                _model = TextEmbedding(model_name(), cache_dir=MODEL_DIR, threads=2)
            except Exception as e:
                _model_failed = True
                print("   [memory: meaning search unavailable, using word matching]", str(e)[:120])
    return _model


def load():
    """Load the model for meaning now. False when it is not available."""
    return _load() is not None


def ready():
    return _model is not None


def embed_many(texts):
    """List of unit vectors (float32 numpy arrays), or None if the model is not available."""
    m = _load()
    if m is None or not texts:
        return None
    with _model_lock:
        vecs = list(m.embed([t[:2000] for t in texts], batch_size=32))
    out = []
    for v in vecs:
        v = _np.asarray(v, dtype=_np.float32)
        n = float(_np.linalg.norm(v))
        out.append(v / n if n else v)
    return out


def embed(text):
    v = embed_many([text])
    return v[0] if v else None


def _blob(v):
    return v.astype("float32").tobytes() if v is not None else None


def _vec(blob):
    return _np.frombuffer(blob, dtype=_np.float32) if blob and _np is not None else None


def _backfill():
    """Give vectors to rows that have none, or that were made with another model (old Ollama rows)."""
    if _load() is None:
        return
    name = model_name()
    for table, text_sql in (("facts", "text"), ("tasks", "request || ' -> ' || coalesce(result, '')"),
                            ("messages", "text")):
        while True:
            rows = _exec(f"SELECT id, {text_sql} AS t FROM {table} WHERE vec IS NULL OR vec_model IS NOT ? "
                         f"ORDER BY id DESC LIMIT 64", (name,), fetch=True)
            if not rows:
                break
            vecs = embed_many([r["t"] or "" for r in rows])
            for r, v in zip(rows, vecs):
                _exec(f"UPDATE {table} SET vec=?, vec_model=? WHERE id=?", (_blob(v), name, r["id"]))
            time.sleep(0.05)


def _keyword_score(query, text):
    q = set(re.findall(r"\w+", query.lower())) - STOP
    t = set(re.findall(r"\w+", text.lower()))
    return len(q & t) / len(q) if q else 0.0


# ---------------------------------------------------------------- categories and importance
CATEGORIES = {
    "health": "health, allergies, illness, medicine, doctor, diet, food I cannot eat",
    "personal": "family, friends, my name, my sister, brother, mother, father, birthday, where I live, my age",
    "preference": "things I like, love, prefer, hate, favourite things, my taste, what I enjoy",
    "work": "my job, school, studies, projects I am building, code, work, university, deadlines",
    "hobby": "games I play, sports, football, music, films, hobbies, my weekend activities",
    "device": "my computer, laptop, phone, headset, hardware, software and settings I use",
    "routine": "my schedule, daily routine, habits, when I wake up, regular plans",
}
_KEYWORDS = [
    ("health", r"allerg|sick|ill|medicine|doctor|diabet|asthma|vegan|vegetarian|can't eat|cannot eat|حساسي|دواء|مريض"),
    ("personal", r"\b(sister|brother|mother|mom|mum|father|dad|wife|husband|son|daughter|friend|birthday|born|live in|"
                 r"my name)\b|اختي|أختي|اخوي|أمي|ابوي|أبي|صديقي|عيد ميلادي"),
    ("preference", r"\b(like|love|prefer|hate|favou?rite|enjoy|can't stand|dislike)\b|بحب|أحب|احب|بكره|أفضل|المفضل"),
    ("work", r"\b(work|job|project|school|university|study|studying|course|boss|client)\b|شغلي|مشروع|جامعة|مدرسة"),
    ("hobby", r"\b(play|playing|game|gaming|football|club|team|music|film|movie|minecraft|valorant|chess)\b|بلعب|العب"),
    ("device", r"\b(pc|computer|laptop|phone|headset|monitor|gpu|keyboard|mouse|windows)\b"),
    ("routine", r"\b(every (day|morning|night|week)|usually|always|wake up|go to bed|weekends?)\b|كل يوم|عادة"),
]
_BASE_IMPORTANCE = {"health": 5, "personal": 4, "work": 4, "preference": 3, "device": 3, "routine": 3, "hobby": 3,
                    "other": 2}
_cat_vecs = None


def categorize(text, vec=None):
    """(category, importance 1-5) for a fact. Word rules first, then meaning."""
    global _cat_vecs
    low = text.lower()
    cat = next((c for c, rx in _KEYWORDS if re.search(rx, low)), None)
    if cat is None and vec is not None:
        if _cat_vecs is None:
            vs = embed_many(list(CATEGORIES.values()))
            _cat_vecs = dict(zip(CATEGORIES, vs)) if vs else {}
        if _cat_vecs:
            best = max(_cat_vecs, key=lambda c: float(vec @ _cat_vecs[c]))
            if float(vec @ _cat_vecs[best]) > 0.25:
                cat = best
    cat = cat or "other"
    imp = _BASE_IMPORTANCE[cat]
    if re.search(r"\b(always|never|important|must|really|very|allergic|don't ever|remember)\b|دائما|أبدا|مهم", low):
        imp += 1
    return cat, max(1, min(5, imp))


# ---------------------------------------------------------------- facts
def add_fact(text, category=None, importance=None, source="user"):
    """Save a fact. If almost the same fact is already stored, that one is updated instead. Returns its id."""
    text = text.strip()
    if not text:
        raise ValueError("There is nothing to remember.")
    if looks_sensitive(text):
        raise ValueError("That looks like a password, card number or secret. I never store those.")
    v = embed(text)
    same = _most_similar_fact(text, v)
    if same and same[0] >= 0.9:
        _exec("UPDATE facts SET text=?, ts=?, vec=?, vec_model=? WHERE id=?",
              (text, _now(), _blob(v), model_name() if v is not None else None, same[1]["id"]))
        return same[1]["id"]
    cat, imp = categorize(text, v)
    last, _ = _exec("INSERT INTO facts (ts, text, embedding, category, importance, source, vec, vec_model) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (_now(), text, None, category or cat, int(importance or imp), source, _blob(v),
                     model_name() if v is not None else None))
    return last


def _most_similar_fact(text, v):
    rows = _exec("SELECT id, text, vec FROM facts", fetch=True)
    best = None
    for r in rows:
        if v is not None and r["vec"]:
            s = float(v @ _vec(r["vec"]))
        else:
            s = 1.0 if r["text"].strip().lower() == text.lower() else 0.0
        if best is None or s > best[0]:
            best = (s, r)
    return best


def list_facts(limit=100, category=None):
    sql = "SELECT id, ts, text, category, importance, source FROM facts"
    args = ()
    if category:
        sql += " WHERE category = ?"; args = (category,)
    return _exec(sql + " ORDER BY importance DESC, id DESC LIMIT ?", (*args, limit), fetch=True)


def update_fact(fact_id, text, category=None, importance=None):
    if looks_sensitive(text):
        raise ValueError("That looks like a password, card number or secret. I never store those.")
    v = embed(text)
    cat, imp = categorize(text, v)
    _, count = _exec("UPDATE facts SET text=?, ts=?, vec=?, vec_model=?, category=?, importance=? WHERE id=?",
                     (text.strip(), _now(), _blob(v), model_name() if v is not None else None, category or cat,
                      int(importance or imp), int(fact_id)))
    return count > 0


def delete_fact(fact_id):
    _, count = _exec("DELETE FROM facts WHERE id = ?", (int(fact_id),))
    return count > 0


def _rank(query, rows, text_of, k, minimum):
    qv = embed(query)
    scored = []
    for r in rows:
        kw = _keyword_score(query, text_of(r))
        v = _vec(r.get("vec")) if qv is not None else None
        if v is not None and len(v) == len(qv):
            s = float(qv @ v) + 0.15 * kw
        else:
            s, need = kw, 0.3
            if s >= need:
                scored.append((s, r))
            continue
        if s >= minimum:
            scored.append((s, r))
    scored.sort(key=lambda x: x[0] + 0.02 * (x[1].get("importance") or 0), reverse=True)
    return scored[:k]


def search_facts(query, k=5, minimum=None):
    """Facts related in MEANING to the query, best first: [{'id', 'ts', 'text', 'category', 'importance', 'score'}]."""
    rows = _exec("SELECT id, ts, text, category, importance, vec FROM facts", fetch=True)
    if not rows:
        return []
    minimum = float(config.get("memory.min_score", 0.27)) if minimum is None else minimum
    found = _rank(query, rows, lambda r: r["text"], k, minimum)
    if found:
        ids = ",".join(str(r["id"]) for _, r in found)
        _exec(f"UPDATE facts SET used = coalesce(used, 0) + 1 WHERE id IN ({ids})")
    return [{"id": r["id"], "ts": r["ts"], "text": r["text"], "category": r.get("category") or "other",
             "importance": r.get("importance") or 2, "score": round(s, 2)} for s, r in found]


# ---------------------------------------------------------------- learning from what he says
_SELF = re.compile(r"(?i)^\W*(jarvis,?\s+)?(i|i'm|im|i am|my|me and)\b|^\W*(أنا|انا|بحب|أحب|احب|بكره|اسمي|عندي)")
_STATEMENT = re.compile(
    r"(?i)\b(like|love|prefer|hate|enjoy|dislike|favou?rite|allergic|can't eat|cannot eat|live in|work (at|on|as)|"
    r"study|studying|my (name|sister|brother|mother|mom|father|dad|friend|wife|birthday|team|club|job|school)|"
    r"i am a|i'm a|always|never|usually|every (day|morning|evening|night|week|weekend)|on weekends|"
    r"i (play|support|own|use|speak|drive|train|go to)|i have (a|an|two|three) (?!question|problem|idea|issue|request))\b"
    r"|بحب|أحب|احب|بكره|المفضل|اسمي|أسكن|ساكن|بشتغل|أدرس|بلعب|عندي")
_NOT = re.compile(r"(?i)(\?|؟|\b(would you|could you|can you|do you|please|remind me|tell me|what|which|who|where|"
                  r"when|how|why|i'd like you|i want you|i want to|i need you|i like you|i love you|i'd like to)\b"
                  r"|^\W*(jarvis,?\s+)?(open|play|search|show|close|start|find|put|add|make|set)\b)")


def learn_from(text, lang="en"):
    """If he states something lasting about himself ('I like gaming laptops'), save it as a fact. Returns the
    saved text, or None. Questions, requests and passwords are never saved."""
    if not config.get("memory.auto_learn", True):
        return None
    t = (text or "").strip()
    if len(t) < 8 or len(t) > 240 or looks_sensitive(t) or _NOT.search(t):
        return None
    if not (_SELF.search(t) and _STATEMENT.search(t)):
        return None
    t = re.sub(r"(?i)^\W*jarvis,?\s+", "", t).rstrip(" .!") + "."
    fact = f"{config.user()} said: {t}"
    try:
        add_fact(fact, source="auto")
    except ValueError:
        return None
    return fact


# ---------------------------------------------------------------- conversations
def add_message(role, text):
    if config.get("memory.save_conversations", True) and not looks_sensitive(text):
        last, _ = _exec("INSERT INTO messages (ts, role, text) VALUES (?, ?, ?)", (_now(), role, text))
        _vec_later("messages", last, text)


def _vec_later(table, row_id, text):
    """Give a new row its vector without slowing the answer down."""
    def run():
        v = embed(text)
        if v is not None:
            _exec(f"UPDATE {table} SET vec=?, vec_model=? WHERE id=?", (_blob(v), model_name(), row_id))
    if _model is not None:
        threading.Thread(target=run, daemon=True).start()


def recent_messages(n=10):
    rows = _exec("SELECT role, text FROM messages ORDER BY id DESC LIMIT ?", (n,), fetch=True)
    return [{"role": r["role"], "content": r["text"]} for r in reversed(rows)]


def search_messages(query, k=4, skip_recent=12, minimum=0.45):
    """Earlier things HE said that are related in meaning (not the last few messages, those are in context)."""
    rows = _exec("SELECT id, ts, role, text, vec FROM messages WHERE role='user' ORDER BY id DESC LIMIT 3000 OFFSET ?",
                 (skip_recent,), fetch=True)
    return [{"ts": r["ts"], "text": r["text"], "score": round(s, 2)}
            for s, r in _rank(query, rows, lambda r: r["text"], k, minimum)]


def clear_conversations():
    _, count = _exec("DELETE FROM messages")
    return count


# ---------------------------------------------------------------- tasks
def add_task(request, result, tools):
    last, _ = _exec("INSERT INTO tasks (ts, request, result, tools) VALUES (?, ?, ?, ?)", (_now(), request, result, tools))
    _vec_later("tasks", last, f"{request} -> {result}")


def search_tasks(query, k=5, minimum=0.4):
    rows = _exec("SELECT ts, request, result, tools, vec FROM tasks ORDER BY id DESC LIMIT 500", fetch=True)
    if not query.strip():
        return rows[:k]
    return [r for _, r in _rank(query, rows, lambda r: r["request"] + " " + (r["result"] or ""), k, minimum)]


def stats():
    out = {}
    for t in ("facts", "messages", "tasks"):
        row = _exec(f"SELECT COUNT(*) n, SUM(vec IS NOT NULL AND vec_model = ?) v FROM {t}", (model_name(),), fetch=True)[0]
        out[t] = {"count": row["n"], "searchable": row["v"] or 0}
    out["model"] = model_name() if ready() else "word matching (model not loaded)"
    return out
