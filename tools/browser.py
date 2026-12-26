"""Browser automation with Playwright, using your installed Edge (or Chrome) and a separate Jarvis profile
(data\\browser_profile). Log in to sites once in that window and the login is remembered.

Pages are read as text plus a numbered list of buttons, links and boxes, so the brain clicks '7' instead of guessing
screen coordinates. Clicking and typing need approval once per task (group 'browser').
Hard rules in code: no typing into password or card fields, no clicking pay/buy/transfer buttons, no banking pages."""
import os, queue, re, threading, time
from core import config
from core.config import ROOT
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
PROFILE = os.path.join(ROOT, "data", "browser_profile")
DOWNLOADS = os.path.join(os.path.expanduser("~"), "Downloads")
SENSITIVE_FIELD = re.compile(r"password|passcode|card.?number|cc-|cvv|cvc|security.?code|iban|routing|pin\b|otp", re.I)
MONEY_BUTTON = re.compile(r"\b(pay|buy|purchase|place (your )?order|checkout|check out|transfer|send money|donate|"
                          r"subscribe now|confirm payment)\b", re.I)
MONEY_PAGE = re.compile(r"(bank|banking|paypal\.com|checkout|payment|/pay\b|billing|wallet)", re.I)

ELEMENTS_JS = r"""
() => {
  const out = []; let n = 0;
  document.querySelectorAll('[data-jarvis-id]').forEach(e => e.removeAttribute('data-jarvis-id'));
  const els = document.querySelectorAll('a[href], button, input, textarea, select, [role=button], [role=link], [role=tab], [role=menuitem], [contenteditable=true], summary');
  for (const e of els) {
    const r = e.getBoundingClientRect();
    const st = getComputedStyle(e);
    if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') continue;
    if (r.bottom < 0 || r.top > innerHeight * 3) continue;
    n += 1; e.setAttribute('data-jarvis-id', String(n));
    const own = e.labels && e.labels[0] ? e.labels[0].innerText : '';
    const label = (e.getAttribute('aria-label') || own || (e.tagName === 'SELECT' ? '' : e.innerText) || e.value || e.placeholder || e.title || e.name || e.alt || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    out.push({id: n, tag: e.tagName.toLowerCase(), type: e.type || '', label: label,
              options: e.tagName === 'SELECT' ? [...e.options].slice(0, 15).map(o => (o.selected ? '*' : '') + o.text.trim().slice(0, 40)) : [],
              checked: e.type === 'checkbox' || e.type === 'radio' ? e.checked : null,
              name: e.name || '', auto: e.autocomplete || '', href: (e.href || '').slice(0, 100), inView: r.top >= 0 && r.top < innerHeight});
    if (n >= 150) break;
  }
  return out;
}
"""


class _Browser:
    """Playwright must stay on one thread, so every browser action is sent to this thread."""
    def __init__(self):
        self.q = queue.Queue()
        self.ctx = self.page = None
        self.elements = {}
        self.came = []               # tabs that opened by themselves
        self.notes = []              # what happened by itself: a new tab, a question of the page, a download
        self.downloads = []          # [name, path or None, "saved" / "running" / "failed: ..."]
        threading.Thread(target=self._loop, daemon=True, name="browser").start()

    def _loop(self):
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        while True:
            fn, args, box, done = self.q.get()
            try:
                if self.ctx is None or not self._alive():
                    self._launch(pw)
                box["result"] = fn(self, *args)
            except Exception as e:
                box["error"] = e
            done.set()

    def _alive(self):
        try:
            self.ctx.pages
            return bool(self.ctx.pages)
        except Exception:
            return False

    def _launch(self, pw):
        os.makedirs(PROFILE, exist_ok=True)
        channel = config.get("browser.channel", "msedge")
        self.ctx = pw.chromium.launch_persistent_context(
            PROFILE, channel=channel, headless=bool(config.get("browser.headless", False)),
            no_viewport=True, args=["--start-maximized", "--disable-blink-features=AutomationControlled"])
        self.ctx.on("close", lambda *_: setattr(self, "ctx", None))          # he closed the window: is_open() must know
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        for p in self.ctx.pages:
            self._watch(p)
        self.ctx.on("page", self._new_tab)

    def _new_tab(self, page):
        self._watch(page)
        self.came.append(page)                                   # _page() looks at it as soon as its address is known

    def _watch(self, page):
        page.on("dialog", self._dialog)
        page.on("download", self._download)

    def _dialog(self, d):
        """alert(): seen and closed. A question ('Delete this?') is answered with Cancel: he decides that himself."""
        try:
            if d.type == "alert":
                d.accept()
            else:
                d.dismiss()
            self.notes.append(f"the page showed a message: '{d.message[:200]}'" + ("" if d.type == "alert" else " (I answered Cancel; he has to confirm that himself in the window)"))
        except Exception:
            pass

    def _download(self, d):
        """Without this, a file the page gives is deleted when the browser closes. Never opened, never over another file."""
        self.downloads.append([d.suggested_filename, None, "running", d])
        self.notes.append(f"a download started: {d.suggested_filename[:100]} (browser_downloads saves it and says when it is complete)")

    def run(self, fn, *args, timeout=60):
        box, done = {}, threading.Event()
        self.q.put((fn, args, box, done))
        if not done.wait(timeout):
            raise ToolError("the browser did not respond in time.", uncertain=True)
        if "error" in box:
            raise box["error"]
        return box.get("result")


_b = None


def is_open():
    """Is his own browser window open? (B().run would open a new one.)"""
    return _b is not None and _b.ctx is not None


def B():
    global _b
    if _b is None:
        _b = _Browser()
    return _b


_INNER = re.compile(r"^(?:edge|chrome|devtools|extension|chrome-extension|chrome-error|view-source):", re.I)      # the browser's own pages, e.g. its list of downloads


def _tabs(b):
    return [p for p in b.ctx.pages if not _INNER.match(p.url or "")]


def _page(b):
    while b.came:                                                # a link opened a new tab: that is where it goes on
        p = b.came.pop(0)
        try:
            if p.url in ("", "about:blank"):
                p.wait_for_url(re.compile(r"^(?!about:blank$).+"), wait_until="commit", timeout=2500)
        except Exception:
            pass
        if not p.is_closed() and not _INNER.match(p.url or ""):
            b.page = p
            b.notes.append("a new tab opened and is in front now")
    pages = _tabs(b)
    if b.page not in pages:
        b.page = pages[-1] if pages else b.ctx.new_page()
    return b.page


def _notes(b):
    out, b.notes[:] = list(b.notes), []
    return (" Note: " + "; ".join(out) + ".") if out else ""


def _line(e):
    extra = ""
    if e.get("options"):
        extra = " options (* = chosen now): " + " | ".join(e["options"])
    if e.get("checked") is not None:
        extra = " [on]" if e["checked"] else " [off]"
    return f"[{e['id']}] {e['tag']}{('/' + e['type']) if e['type'] and e['tag'] != 'select' else ''} \"{e['label']}\"{extra}"


def _snapshot(b, text_chars=1500, max_elements=60):
    page = _page(b)
    try:
        page.wait_for_load_state("domcontentloaded", timeout=8000)
    except Exception:
        pass
    els = page.evaluate(ELEMENTS_JS)
    b.elements = {e["id"]: e for e in els}
    text = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    lines = [_line(e) for e in els[:max_elements]]
    if len(els) > max_elements:
        lines.append(f"... and {len(els) - max_elements} more (browser_elements shows them)")
    return (f"Page: {page.title()} | {page.url}{_notes(b)}\nVisible text (start):\n{text[:text_chars]}\n\nElements you can use "
            f"(number, kind, label):\n" + "\n".join(lines))


def _box(b, target):
    """A box to type into. Its own label first: 'Search' was found as a heading before, and typing into that failed."""
    t = str(target).strip()
    if not t.isdigit():
        page = _page(b)
        loc = page.get_by_role("textbox", name=t).or_(page.get_by_role("searchbox", name=t)).or_(
            page.get_by_role("combobox", name=t)).or_(page.get_by_placeholder(t))
        if loc.count():
            return loc.first, {"label": t, "type": "", "name": "", "auto": "", "tag": ""}
    return _target(b, target)


def _click(b, loc):
    """Click like a person: when another layer lies over the text (chess.com's bot groups), that layer gets the click."""
    try:
        loc.click(timeout=4000)
    except Exception as e:
        box = loc.bounding_box() if "intercepts pointer events" in str(e) else None
        if not box:
            raise
        _page(b).mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def _target(b, target):
    page = _page(b)
    t = str(target).strip()
    if t.isdigit():
        if int(t) not in b.elements:
            raise ToolError(f"there is no element {t}; call browser_elements to see the current numbers")
        loc = page.locator(f'[data-jarvis-id="{t}"]')
        if loc.count() == 0:                                     # numbers belong to the page they were read from
            raise ToolError(f"number {t} is from an older state of the page and is not there any more. Call browser_elements for the current numbers")
        return loc.first, b.elements[int(t)]
    loc = page.get_by_role("button", name=t).or_(page.get_by_role("link", name=t)).or_(page.get_by_text(t, exact=False))
    if loc.count() == 0:
        loc = page.get_by_placeholder(t).or_(page.get_by_label(t))
    if loc.count() == 0:
        raise ToolError(f"nothing on the page matches '{t}'")
    return loc.first, {"label": t, "type": "", "name": "", "auto": "", "tag": ""}


def _guard_page(b):
    if MONEY_PAGE.search(_page(b).url):
        raise ToolError("this looks like a payment or banking page. I never act on those: please take over here.")


@tool("browser_open", "Open a web page in Jarvis's automation browser (Edge with its own logged-in profile) and "
      "return its text and a numbered list of buttons/links/boxes to use with browser_click / browser_type.",
      {"url": S("full address or site name")}, untrusted=True)
def browser_open(url):
    u = url.strip()
    if not re.match(r"^https?://", u):
        u = "https://" + u

    def go(b):
        page = _page(b)
        page.goto(u, wait_until="domcontentloaded", timeout=30000)
        try:
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:
            pass
        return _snapshot(b)
    return B().run(go)


@tool("browser_read", "Read the full text of the current page in the automation browser.", untrusted=True)
def browser_read():
    def go(b):
        page = _page(b)
        text = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
        return f"Page: {page.title()} | {page.url}\n" + re.sub(r"\n\s*\n+", "\n", text)[:10000]
    return B().run(go)


@tool("browser_elements", "List the numbered buttons, links and boxes on the current page again (after it changed).",
      untrusted=True)
def browser_elements():
    return B().run(lambda b: _snapshot(b, text_chars=600, max_elements=120))


@tool("browser_click", "Click an element in the automation browser: its number from the list, or its visible text.",
      {"target": S("element number, e.g. '7', or visible text")}, risk=CONFIRM, group="browser",
      untrusted=True, describe=lambda a: f"click '{a.get('target')}' in the browser")
def browser_click(target):
    def go(b):
        _guard_page(b)
        loc, info = _target(b, target)
        if MONEY_BUTTON.search(info.get("label", "")):
            raise ToolError(f"'{info['label']}' looks like a payment button. I never click those: please do it yourself.")
        before = _page(b).url

        def seen():
            try:
                return _page(b).inner_text("body", timeout=3000)[:6000]
            except Exception:
                return None
        text_before = seen()
        _click(b, loc)
        time.sleep(1.2)
        page = _page(b)
        text_after = seen()
        if page.url != before:
            changed = "the page changed"
        elif b.notes:
            changed = "same page; see the note"
        elif text_before is not None and text_before == text_after:
            changed = "same page, and NOTHING on it changed: the click may not have worked - check before saying it did"
        else:
            changed = "same page, its content changed"
        return f"Clicked '{info.get('label') or target}'. Now: {page.title()} | {page.url} ({changed}).\n" + \
               _snapshot(b, text_chars=800, max_elements=40)
    return B().run(go)


@tool("browser_type", "Type text into a box in the automation browser (number from the list, or its label). "
      "Never for passwords or payment details.",
      {"target": S("element number or label"), "text": S("text to type"),
       "press_enter": {"type": "boolean", "description": "press Enter after typing"}}, risk=CONFIRM, group="browser",
      required=["target", "text"], describe=lambda a: f"type '{str(a.get('text'))[:60]}' into '{a.get('target')}' in the browser")
def browser_type(target, text, press_enter=False):
    def go(b):
        _guard_page(b)
        loc, info = _box(b, target)
        kind = " ".join(str(info.get(k, "")) for k in ("type", "name", "auto", "label"))
        try:
            kind += " " + (loc.get_attribute("type") or "") + " " + (loc.get_attribute("autocomplete") or "")
        except Exception:
            pass
        if SENSITIVE_FIELD.search(kind):
            raise ToolError("that is a password or payment field. I never type into those: please fill it in yourself.")
        loc.fill(str(text), timeout=10000)
        value = ""
        try:
            value = loc.input_value(timeout=2000)
        except Exception:
            pass
        if press_enter:
            loc.press("Enter")
            time.sleep(1.5)
        ok = "Verified: the box now contains the text." if value == str(text) else f"But the box now contains '{value[:80]}', not exactly that: check it." if value else "(could not read the box back)"
        page = _page(b)
        return f"Typed into '{info.get('label') or target}'. {ok} Now: {page.title()} | {page.url}{_notes(b)}"
    return B().run(go)


@tool("browser_press", "Press a key in the automation browser, e.g. Enter, Escape, PageDown, Control+L.",
      {"key": S("key name")}, risk=CONFIRM, group="browser", describe=lambda a: f"press {a.get('key')} in the browser")
def browser_press(key):
    def go(b):
        _guard_page(b)
        _page(b).keyboard.press(key)
        time.sleep(0.8)
        return f"Pressed {key}. Now: {_page(b).title()} | {_page(b).url}{_notes(b)}"
    return B().run(go)


@tool("browser_scroll", "Scroll the page in the automation browser.", {"direction": {"type": "string", "enum": ["up", "down"]}}, untrusted=True)
def browser_scroll(direction):
    def go(b):
        _page(b).mouse.wheel(0, 900 if direction == "down" else -900)
        time.sleep(0.6)
        at = _page(b).evaluate("() => { const h = document.documentElement.scrollHeight - innerHeight; return h < 4 ? 100 : Math.round(scrollY / h * 100) }")
        return f"{at}% of the way down." + (" That is the end of the page.\n" if at >= 99 else "\n") + _snapshot(b, text_chars=800, max_elements=50)
    return B().run(go)


@tool("browser_find", "Find words on the page in the automation browser, scroll there and read the text around them.", {"text": S("the words to find")}, untrusted=True)
def browser_find(text):
    def go(b):
        page = _page(b)
        loc = page.get_by_text(text, exact=False)
        n = loc.count()
        shown = next((loc.nth(i) for i in range(min(n, 20)) if loc.nth(i).is_visible()), None)
        if shown is None:
            raise ToolError(f"'{text}' is not on this page" + (" where it can be seen" if n else "") + ". Try other words or browser_read.")
        shown.scroll_into_view_if_needed(timeout=5000)
        around = shown.evaluate("e => { let x = e; while (x.parentElement && (x.innerText || '').length < 300) x = x.parentElement; return x.innerText || '' }")
        at = max(0, around.lower().find(text.lower()) - 500)
        return f"Found '{text}' ({n} place{'s' if n != 1 else ''}). Around the first one:\n{around[at:at + 1500]}"
    return B().run(go)


@tool("browser_go", "Go back, go forward or reload the page in the automation browser.", {"where": {"type": "string", "enum": ["back", "forward", "reload"]}}, untrusted=True)
def browser_go(where):
    def go(b):
        page = _page(b)
        was = page.url
        if where == "reload":
            page.reload(wait_until="domcontentloaded", timeout=30000)
        else:
            (page.go_back if where == "back" else page.go_forward)(wait_until="domcontentloaded", timeout=30000)
            if page.url == was:
                raise ToolError(f"there is no page to go {where} to")
        return _snapshot(b, text_chars=800)
    return B().run(go)


@tool("browser_tabs", "The tabs of the automation browser: list them, switch to one, or close one.",
      {"action": {"type": "string", "enum": ["list", "switch", "close"]}, "number": {"type": "integer", "description": "which tab, from the list (for switch and close)"}},
      required=["action"], risk=CONFIRM, group="browser", untrusted=True, describe=lambda a: f"{a.get('action')} browser tab {a.get('number') or ''}".strip())
def browser_tabs(action, number=0):
    def go(b):
        _page(b)
        pages = _tabs(b)
        if action != "list":
            if not 1 <= int(number or 0) <= len(pages):
                raise ToolError(f"there is no tab {number}: there are {len(pages)}")
            p = pages[int(number) - 1]
            if action == "switch":
                b.page = p
                p.bring_to_front()
                return f"Tab {number} is in front.\n" + _snapshot(b, text_chars=800, max_elements=40)
            if len(pages) == 1:
                raise ToolError("that is the last tab: closing it would close the browser")
            p.close()
            pages = _tabs(b)
            if b.page not in pages:
                b.page = pages[-1]
        return ("Closed. " if action == "close" else "") + "Tabs: " + "; ".join(f"{i}. {p.title()[:60] or 'empty'} | {p.url[:100]}{' (in front)' if p == b.page else ''}" for i, p in enumerate(pages, 1))
    return B().run(go)


@tool("browser_select", "Choose an option in a dropdown list of the page (elements of kind 'select'), or switch a checkbox on or off.",
      {"target": S("element number, or its label"), "option": S("the option's words; for a checkbox: on or off")}, risk=CONFIRM, group="browser",
      describe=lambda a: f"choose '{a.get('option')}' in '{a.get('target')}' in the browser")
def browser_select(target, option):
    def go(b):
        _guard_page(b)
        page, t = _page(b), str(target).strip()
        if t.isdigit():
            loc, info = _target(b, t)
        else:
            loc = page.get_by_label(t).or_(page.get_by_role("combobox", name=t)).or_(page.get_by_role("checkbox", name=t))
            if loc.count() == 0:
                raise ToolError(f"there is no list or checkbox called '{t}'")
            loc, info = loc.first, {"label": t}
        kind = loc.evaluate("e => e.tagName === 'SELECT' ? 'select' : (e.type || e.getAttribute('role') || '')")
        if kind in ("checkbox", "radio", "switch"):
            want = str(option).strip().lower() in ("on", "true", "yes", "1", "checked")
            loc.set_checked(want, timeout=5000)
            if loc.is_checked() != want:
                raise ToolError("it did not change")
            return f"'{info.get('label')}' is {'on' if want else 'off'} now.{_notes(b)}"
        if kind != "select":
            raise ToolError("that is not a dropdown list. Click it, then click the option in the list that opens")
        names = loc.evaluate("e => [...e.options].map(o => o.text.trim())")
        o = str(option).strip().casefold()
        fit = [n for n in names if n.casefold() == o] or [n for n in names if o in n.casefold()]
        if len(set(fit)) != 1:
            raise ToolError((f"'{option}' fits several options" if fit else f"there is no option '{option}'") + ": " + " | ".join((fit or names)[:30]))
        loc.select_option(label=fit[0], timeout=5000)
        got = loc.evaluate("e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text.trim() : ''")
        if got != fit[0]:
            raise ToolError(f"it is still '{got}'")
        return f"Chose '{got}', checked: it is chosen now.{_notes(b)}"
    return B().run(go)


@tool("browser_downloads", "Finish and list the downloads of the automation browser: saves them in the Downloads folder and says which are really complete. Use it after a click that "
      "starts a download; a started download is not a finished one.", {}, untrusted=True)
def browser_downloads():
    from core.backup import safe_name
    folder = DOWNLOADS

    def go(b):
        for row in b.downloads:
            if row[2] != "running":
                continue
            name = os.path.basename(row[0].replace("\\", "/"))
            if not safe_name(name):
                name = re.sub(r"[^\w. -]", "_", name).strip(" .") or "download"
                name = name if safe_name(name) else "download_" + name
            stem, ext = os.path.splitext(name)
            path, n = os.path.join(folder, name), 2
            while os.path.exists(path):
                path, n = os.path.join(folder, f"{stem} ({n}){ext}"), n + 1
            try:
                os.makedirs(folder, exist_ok=True)
                row[3].save_as(path)                             # waits until it is complete
                row[1], row[2] = path, f"complete, {os.path.getsize(path):,} bytes"
            except Exception as e:
                row[2] = "failed: " + str(e)[:120]
            row[3] = None
        b.downloads[:] = b.downloads[-20:]
        return "; ".join(f"{r[0]}: {r[2]}" + (f", saved as {r[1]}" if r[1] else "") for r in b.downloads) or "Nothing was downloaded in this browser window."
    return B().run(go, timeout=600)


@tool("browser_wait_for", "Wait until some text appears on the page (up to 30 seconds). Use it to confirm a result.",
      {"text": S("text to wait for")})
def browser_wait_for(text):
    def go(b):
        try:
            _page(b).get_by_text(text, exact=False).first.wait_for(timeout=30000)
            return f"Confirmed: '{text}' is on the page."
        except Exception:
            raise ToolError(f"'{text}' did not appear within 30 seconds")
    return B().run(go, timeout=40)
