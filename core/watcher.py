"""Website monitor: watches pages, prices, news and words, and tells him when something IMPORTANT changes.

Rules live in data\\watches.json (his own, on this PC). Kinds:
  page   a page (or part of it: a CSS selector) - tells him what is new, ignores clocks/counters churn
  price  a product price (from the shop's product data, meta tags, a selector or the text) - drops, below/above
  news   new headlines for a topic (Google News RSS, free) or from any RSS/Atom feed, optional keywords
  text   a word or sentence that appears (or disappears: "sold out" gone = back in stock)
Checks are polite: at least every 15 minutes per rule, one request at a time, a browser-like User-Agent, 3 MB max.
Notices: spoken + tray + chat + the phone page (events.notify 'watch'), and a phone push if phone.push is on."""
import datetime, hashlib, json, os, re, threading, time
from urllib.parse import quote_plus, urlparse
from core import config
from core.config import ROOT

PATH = os.path.join(ROOT, "data", "watches.json")
KINDS = ("page", "price", "news", "text")
MIN_EVERY = 15
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 "
      "Jarvis-monitor")
_lock = threading.RLock()
_started = False


# ---------------------------------------------------------------- rules
def _load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"next_id": 1, "rules": []}
    except Exception:
        # a damaged file is kept aside, never silently overwritten
        os.replace(PATH, PATH + f".damaged-{int(time.time())}")
        return {"next_id": 1, "rules": []}


def _save(data):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def rules():
    with _lock:
        return _load()["rules"]


def find(ref):
    ref = str(ref or "").strip().lower()
    rs = rules()
    for r in rs:
        if ref.lstrip("#").isdigit() and r["id"] == int(ref.lstrip("#")):
            return r
    for r in rs:
        if ref and (ref == r["name"].lower() or ref in r["name"].lower() or ref in (r.get("url") or "").lower()
                    or ref in (r.get("query") or "").lower()):
            return r
    return None


def _update(rule_id, **changes):
    with _lock:
        data = _load()
        for r in data["rules"]:
            if r["id"] == rule_id:
                r.update(changes)
                _save(data)
                return r
    return None


def check_url(url):
    p = urlparse(url or "")
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("Only web addresses (http:// or https://) can be watched.")
    return url


def add(name="", kind="", url="", query="", selector="", keywords=None, below=None, above=None, drop_percent=None,
        when="appears", every=60, near=None):
    """A new rule. kind is guessed: a topic without an address is news, a price limit is price, words are text."""
    keywords = [k.strip() for k in (keywords.split(",") if isinstance(keywords, str) else (keywords or [])) if k.strip()]
    if url:
        check_url(url)
    if not kind:
        kind = ("news" if (query and not url) or re.search(r"(?i)(rss|atom|feed)", url or "") else
                "price" if below is not None or above is not None or drop_percent is not None else
                "text" if keywords else "page")
    if kind not in KINDS:
        raise ValueError(f"The kind must be one of {', '.join(KINDS)}.")
    if kind == "news" and not (query or url):
        raise ValueError("Which topic (or feed address) should I watch?")
    if kind != "news" and not url:
        raise ValueError("Which web address should I watch?")
    if kind == "text" and not keywords:
        raise ValueError("Which word or sentence should I look for?")
    every = max(MIN_EVERY, int(every or 60))
    with _lock:
        data = _load()
        if len(data["rules"]) >= int(config.get("watch.max_rules", 40)):
            raise ValueError("That is the most watches I keep; remove one first.")
        rid = data["next_id"]
        data["next_id"] += 1
        host = urlparse(url).netloc.replace("www.", "") if url else ""
        rule = {"id": rid, "name": (name or query or host or f"watch {rid}").strip()[:60], "kind": kind, "url": url,
                "query": query, "selector": selector, "keywords": keywords, "when": when,
                "below": float(below) if below not in (None, "") else None,
                "above": float(above) if above not in (None, "") else None,
                "drop_percent": float(drop_percent) if drop_percent not in (None, "") else None,
                "near": float(near) if near not in (None, "") else None,
                "every": every, "enabled": True, "created": datetime.datetime.now().isoformat(timespec="seconds"),
                "state": {}}
        data["rules"].append(rule)
        _save(data)
        return rule


def remove(rule_id):
    with _lock:
        data = _load()
        n = len(data["rules"])
        data["rules"] = [r for r in data["rules"] if r["id"] != rule_id]
        _save(data)
        return len(data["rules"]) < n


def set_enabled(rule_id, on):
    return _update(rule_id, enabled=bool(on))


# ---------------------------------------------------------------- fetching
_session = None


def _get(url, timeout=20):
    global _session
    import requests
    if _session is None:
        _session = requests.Session()
        _session.headers.update({"User-Agent": UA, "Accept-Language": "en,ar;q=0.8"})
    r = _session.get(url, timeout=timeout, stream=True)
    r.raise_for_status()
    body = b""
    for chunk in r.iter_content(65536):
        body += chunk
        if len(body) > 3_000_000:
            break
    enc = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else None
    if not enc:
        m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', body[:4000], re.I)
        enc = m.group(1).decode() if m else "utf-8"
    return body.decode(enc, errors="replace")


def _doc(html):
    import lxml.html
    return lxml.html.fromstring(html or "<html></html>")


def _select(doc, selector):
    if not selector:
        return [doc]
    try:
        return doc.cssselect(selector)
    except Exception:
        try:
            return doc.xpath(selector)
        except Exception:
            raise ValueError(f"The part '{selector}' is not a CSS selector I can read.")


_CHURN = [re.compile(p, re.I) for p in (
    r"\b\d{1,2}:\d{2}(:\d{2})?\s*(am|pm)?\b",                       # clocks
    r"\b\d+\s*(seconds?|minutes?|mins?|hours?|hrs?|days?)\s+ago\b",  # "5 minutes ago"
    r"\b(updated|last updated)\b.*$",
    r"\b\d{1,3}(,\d{3})+\s*(views|visitors|watching)\b", r"\b\d+\s*(views|visitors|watching|online)\b",
    r"©\s*\d{4}")]


def page_lines(html, selector=""):
    """The readable lines of the page (or its part), without scripts, menus' clock/counter churn."""
    doc = _doc(html)
    for bad in doc.xpath("//script|//style|//noscript|//svg|//template"):
        bad.drop_tree()
    lines = []
    for node in _select(doc, selector):
        text = node.text_content() if hasattr(node, "text_content") else str(node)
        for ln in re.split(r"[\r\n]+", text):
            ln = re.sub(r"\s+", " ", ln).strip()
            if len(ln) < 4:
                continue
            key = ln
            for rx in _CHURN:
                key = rx.sub("", key)
            if len(key.strip()) >= 4:
                lines.append(ln)
    return lines


def _key(ln):
    for rx in _CHURN:
        ln = rx.sub("", ln)
    return re.sub(r"\s+", " ", ln).strip().lower()


# ---------------------------------------------------------------- prices
_MONEY = re.compile(r"(?:(?P<c1>[$€£₪]|USD|EUR|GBP|ILS|NIS|JOD|AED|SAR)\s?(?P<n1>\d[\d,.\s]*\d|\d))|"
                    r"(?:(?P<n2>\d[\d,.\s]*\d|\d)\s?(?P<c2>[$€£₪]|USD|EUR|GBP|ILS|NIS|JOD|AED|SAR|شيكل|دينار|"
                    r"دولار))", re.I)


def _num(s):
    s = re.sub(r"[^\d,.]", "", str(s))
    if not s:
        return None
    if "," in s and "." in s:                                   # 1,299.99 or 1.299,99
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".") if len(s.split(",")[-1]) == 2 else s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _jsonld_prices(doc):
    out = []

    def walk(o):
        if isinstance(o, list):
            for x in o:
                walk(x)
        elif isinstance(o, dict):
            if "offers" in o:
                offers = o["offers"] if isinstance(o["offers"], list) else [o["offers"]]
                for of in offers:
                    if isinstance(of, dict):
                        p = of.get("price") or of.get("lowPrice")
                        if p is not None and _num(p) is not None:
                            out.append((_num(p), of.get("priceCurrency") or "",
                                        str(of.get("availability", "")).rsplit("/", 1)[-1]))
            for v in o.values():
                if isinstance(v, (dict, list)):
                    walk(v)
    for s in doc.xpath('//script[@type="application/ld+json"]'):
        try:
            walk(json.loads(s.text_content()))
        except Exception:
            continue
    return out


class Unsure(ValueError):
    """More than one price on the page and nothing says which one is the product's."""


def find_price(html, selector="", near=None):
    """(price, currency, how, availability) or None. The shop's own product data first: it is the reliable one.
    Plain page text is only trusted when it has ONE price, or when he said roughly what it is (near)."""
    doc = _doc(html)
    if not selector:
        p = _jsonld_prices(doc)
        if p:
            return p[0][0], p[0][1], "product data", p[0][2]
        for xp, cur_xp in (('//meta[@itemprop="price"]/@content', '//meta[@itemprop="priceCurrency"]/@content'),
                           ('//meta[@property="product:price:amount"]/@content',
                            '//meta[@property="product:price:currency"]/@content'),
                           ('//meta[@property="og:price:amount"]/@content', '//meta[@property="og:price:currency"]/@content'),
                           ('//*[@itemprop="price"]/@content', '//*[@itemprop="priceCurrency"]/@content')):
            v = doc.xpath(xp)
            if v and _num(v[0]) is not None:
                c = doc.xpath(cur_xp)
                return _num(v[0]), (c[0] if c else ""), "price tag", ""
    if not selector:
        for bad in doc.xpath("//script|//style|//noscript"):
            bad.drop_tree()
    found = []
    for node in _select(doc, selector):
        text = node.text_content() if hasattr(node, "text_content") else str(node)
        for m in _MONEY.finditer(text):
            v = _num(m.group("n1") or m.group("n2"))
            if v:
                found.append((v, m.group("c1") or m.group("c2") or ""))
        if selector and not found and _num(text) is not None:
            return _num(text), "", "the part you chose", ""
    if not found:
        return None
    how = "the part you chose" if selector else "page text"
    if near not in (None, ""):
        v, c = min(found, key=lambda x: abs(x[0] - float(near)))
        if abs(v - float(near)) <= max(1.0, 0.4 * float(near)):
            return v, c, how + f" (the one near {float(near):g})", ""
        raise Unsure(f"no price near {float(near):g} on that page; I see " + ", ".join(
            _fmt_money(v, c) for v, c in _distinct(found)[:6]))
    if selector or len(_distinct(found)) == 1:
        return found[0][0], found[0][1], how, ""
    raise Unsure("that page shows several prices (" + ", ".join(_fmt_money(v, c) for v, c in _distinct(found)[:6]) +
                 "), so I will not guess: tell me roughly what the price is now (near=...) or which part of the page")


def _distinct(found):
    out = []
    for v, c in found:
        if _fmt_money(v, c) not in [_fmt_money(*x) for x in out]:
            out.append((v, c))
    return out


# ---------------------------------------------------------------- news
def news_url(rule):
    if rule.get("url"):
        return rule["url"]
    lang = str(config.get("watch.news_language", "en"))
    region = str(config.get("watch.news_region", "US"))
    if re.search(r"[\u0600-\u06FF]", rule.get("query") or ""):          # an Arabic topic: Arabic news
        lang, region = "ar", str(config.get("watch.news_region_arabic", "PS"))
    return (f"https://news.google.com/rss/search?q={quote_plus(rule['query'])}&hl={lang}&gl={region}"
            f"&ceid={region}:{lang}")


def parse_feed(xml):
    """[(id, title, link, source)] from RSS or Atom."""
    from lxml import etree
    root = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml,
                            parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
    if root is None:
        return []
    items = []
    for it in root.iter():
        tag = etree.QName(it).localname if isinstance(it.tag, str) else ""
        if tag not in ("item", "entry"):
            continue
        get = {etree.QName(c).localname: c for c in it if isinstance(c.tag, str)}
        title = (get["title"].text or "").strip() if "title" in get else ""
        link = ""
        if "link" in get:
            link = get["link"].get("href") or (get["link"].text or "")
        guid = (get.get("guid").text if get.get("guid") is not None else "") or (get.get("id").text if get.get("id")
                                                                                 is not None else "") or link or title
        src = (get["source"].text or "").strip() if "source" in get else ""
        if title:
            items.append((hashlib.sha1(str(guid).encode()).hexdigest()[:16], title, link.strip(), src))
    return items


# ---------------------------------------------------------------- checking
def _fmt_money(v, cur):
    return (f"{v:,.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{v:,.0f}") + (f" {cur}" if cur else "")


def _clip(s, n=110):
    s = re.sub(r"\s+", " ", str(s)).strip()
    s = s[:n].rstrip() + ("..." if len(s) > n else "")
    return s.rstrip("?!") or s                         # page text never ends as a question to him


def evaluate(rule, html, now=None):
    """Compares the page with what was seen last time. Returns (notices, new_state). Never fetches."""
    st = dict(rule.get("state") or {})
    first = not st.get("seen_once")
    notes = []
    name = rule["name"]
    kind = rule["kind"]
    if kind == "price":
        found = find_price(html, rule.get("selector", ""), st.get("price") if st.get("price") is not None
                           else rule.get("near"))
        if not found or found[0] is None:
            raise ValueError("I could not find a price on that page" + (" in that part" if rule.get("selector") else
                                                                       ". Tell me which part of the page holds it"))
        price, cur, how, avail = found
        last = st.get("price")
        cur = cur or st.get("currency", "")
        hist = (st.get("history") or [])[-29:] + [[datetime.datetime.now().isoformat(timespec="minutes"), price]]
        if not first and last is not None and price != last:
            change = (price - last) / last * 100 if last else 0
            crossed_below = rule.get("below") is not None and price <= rule["below"] < last
            crossed_above = rule.get("above") is not None and price >= rule["above"] > last
            dropped = change <= -(rule.get("drop_percent") or 1.0)
            rose = change >= 5 and rule.get("below") is None
            if crossed_below:
                notes.append(f"{name} is now {_fmt_money(price, cur)}, below your limit of "
                             f"{_fmt_money(rule['below'], cur)} (was {_fmt_money(last, cur)}).")
            elif crossed_above:
                notes.append(f"{name} went up to {_fmt_money(price, cur)}, above {_fmt_money(rule['above'], cur)}.")
            elif dropped:
                notes.append(f"{name} dropped {abs(change):.0f}%: {_fmt_money(last, cur)} → {_fmt_money(price, cur)}.")
            elif rose:
                notes.append(f"{name} went up {change:.0f}%: {_fmt_money(last, cur)} → {_fmt_money(price, cur)}.")
        elif first and rule.get("below") is not None and price <= rule["below"]:
            notes.append(f"{name} is already {_fmt_money(price, cur)}, below your limit of "
                         f"{_fmt_money(rule['below'], cur)}.")
        if avail and st.get("availability") and avail != st["availability"] and "InStock" in avail:
            notes.append(f"{name} is back in stock.")
        st.update(price=price, currency=cur, how=how, availability=avail, history=hist,
                  value=_fmt_money(price, cur))
    elif kind == "news":
        items = parse_feed(html)
        if not items and first:
            raise ValueError("That address did not give me any headlines")
        kws = [k.lower() for k in rule.get("keywords") or []]
        seen = set(st.get("seen") or [])
        fresh = [i for i in items if i[0] not in seen and (not kws or any(k in i[1].lower() for k in kws))]
        if not first and fresh:
            heads = "; ".join(_clip(t, 90) + (f" ({s})" if s else "") for _, t, _, s in fresh[:3])
            more = f" and {len(fresh) - 3} more" if len(fresh) > 3 else ""
            notes.append(f"News on {name}: {heads}{more}.")
        st["seen"] = ([i[0] for i in items] + [x for x in st.get("seen", []) if x not in {i[0] for i in items}])[:300]
        st["latest"] = [[t, l, s] for _, t, l, s in items[:8]]
        st["value"] = _clip(items[0][1], 80) if items else "no headlines"
    elif kind == "text":
        lines = page_lines(html, rule.get("selector", ""))
        text = " ".join(lines).lower()
        found = [k for k in rule["keywords"] if k.lower() in text]
        was = set(st.get("found") or [])
        if rule.get("when") == "disappears":
            gone = [k for k in rule["keywords"] if k in was and k not in found]
            if not first and gone:
                notes.append(f"On {name}, '{gone[0]}' is gone from the page" +
                             (" (it may be back in stock)." if re.search(r"(?i)sold out|out of stock|unavailable|"
                                                                          r"نفد|غير متوفر", gone[0]) else "."))
        else:
            new = [k for k in found if k not in was]
            if new and (not first or config.get("watch.alert_on_first", False)):
                ln = next((l for l in lines if new[0].lower() in l.lower()), "")
                notes.append(f"'{new[0]}' is now on {name}: {_clip(ln)}." if ln else f"'{new[0]}' is now on {name}.")
        st["found"] = found
        st["value"] = ("found: " + ", ".join(found)) if found else "not on the page"
    else:   # page
        lines = page_lines(html, rule.get("selector", ""))
        if not lines:
            raise ValueError("That page (or part) has no text I can read" + (": it may need a browser (JavaScript)"
                                                                             if not rule.get("selector") else ""))
        keys = [_key(l) for l in lines]
        old = set(st.get("keys") or [])
        added = [l for l, k in zip(lines, keys) if k and k not in old]
        removed = len(old - set(keys))
        size = max(1, len(set(keys) | old))
        share = (len(added) + removed) / size
        kws = [k.lower() for k in rule.get("keywords") or []]
        hit = [l for l in added if any(k in l.lower() for k in kws)] if kws else []
        min_share = float(config.get("watch.min_change", 0.03))
        if not first and (hit or (added and share >= min_share)):
            show = hit or added
            notes.append(f"{name} changed: " + "; ".join(_clip(l, 90) for l in show[:2]) +
                         (f" (+{len(show) - 2} more)" if len(show) > 2 else "") + ".")
        st["keys"] = sorted(set(keys))[:3000]
        st["value"] = f"{len(lines)} lines" + (f", {len(added)} new" if not first and added else "")
    st["seen_once"] = True
    return notes, st


def check(rule, fetch=None, now=None):
    """Fetches and evaluates one rule, saves the state. Returns the notices (possibly [])."""
    fetch = fetch or _get
    now = now or time.time()
    st = dict(rule.get("state") or {})
    try:
        url = news_url(rule) if rule["kind"] == "news" else rule["url"]
        html = fetch(url)
        notes, st = evaluate(rule, html)
        st.update(checked=now, ok=True, error="", fails=0)
    except Exception as e:
        fails = int(st.get("fails", 0)) + 1
        msg = str(e)
        if "403" in msg or "401" in msg:
            msg = "the site refuses automatic readers (" + msg[:60] + ")"
        st.update(checked=now, ok=False, error=_clip(msg, 140), fails=fails)
        notes = [f"I cannot check {rule['name']} any more: {_clip(msg, 100)}."] if fails == 3 else []
    if notes:
        st["last_alert"] = now
        st["alerts"] = (st.get("alerts") or [])[-19:] + [[datetime.datetime.now().isoformat(timespec="minutes"),
                                                          n] for n in notes]
    _update(rule["id"], state=st)
    return notes


def due(now=None):
    now = now or time.time()
    out = []
    for r in rules():
        if not r.get("enabled", True):
            continue
        st = r.get("state") or {}
        every = r["every"] * 60 * (4 if st.get("fails", 0) >= 3 else 1)       # failing sites: 4x less often
        if now - float(st.get("checked") or 0) >= every:
            out.append(r)
    return out


def deliver(note):
    from core import events, push
    events.notify("watch", note, title="Jarvis monitor")      # notify() also sends it to the phone


def run_due(fetch=None, deliver_fn=None, now=None):
    """One round: every rule that is due, one after the other (one site at a time)."""
    deliver_fn = deliver_fn or deliver
    sent = []
    for r in due(now):
        for n in check(r, fetch, now):
            deliver_fn(n)
            sent.append(n)
    return sent


def start():
    global _started
    if _started or not config.get("watch.enabled", True):
        return
    _started = True

    def loop():
        from core import background
        time.sleep(45)                                  # let Jarvis start first
        while True:
            try:
                if not background.is_paused():
                    run_due()
            except Exception as e:
                print("   [monitor]", e)
            time.sleep(60)
    threading.Thread(target=loop, daemon=True, name="monitor").start()


def describe(r):
    st = r.get("state") or {}
    what = {"page": "page", "price": "price", "news": "news", "text": "words"}[r["kind"]]
    rule = ""
    if r["kind"] == "price":
        rule = (f", tell you below {r['below']:g}" if r.get("below") is not None else "") + \
               (f", above {r['above']:g}" if r.get("above") is not None else "")
    if r.get("keywords"):
        rule += (", words: " if r["kind"] != "text" else f", when {r.get('when', 'appears')}: ") + ", ".join(r["keywords"])
    when = datetime.datetime.fromtimestamp(st["checked"]).strftime("%H:%M") if st.get("checked") else "not yet"
    status = ("OK" if st.get("ok") else f"PROBLEM: {st.get('error')}") if st.get("checked") else "waiting"
    return (f"#{r['id']} {r['name']} ({what}{rule}; every {r['every']} min{'; PAUSED' if not r.get('enabled', True) else ''})"
            f" - now: {st.get('value', '-')} - checked {when}, {status}")
