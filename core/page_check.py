"""Opens a page Jarvis made in a hidden browser and uses it like a person: starts the game, presses keys, clicks buttons, fills boxes.
Started by core/builder.py as its own process, so a page with an endless loop can be ended.

python page_check.py <file.html> <game|website|app> <browser channel>      prints one line: @@RESULT {json}"""
import base64, io, json, os, pathlib, re, sys, time

START = re.compile(r"(?i)^\W*(start|play|new game|begin|go|tap to|click to|press|ابدأ|إبدأ|ابدا|العب|إلعب|لعبة جديدة|انطلق)")


def look(page):
    from PIL import Image
    return Image.open(io.BytesIO(page.screenshot(type="jpeg", quality=60, animations="allow"))).convert("RGB")


def jpeg(img):
    img = img.copy(); img.thumbnail((960, 960))
    b = io.BytesIO(); img.save(b, "JPEG", quality=70)
    return base64.b64encode(b.getvalue()).decode()


def changed(a, b):
    """Share of the picture that is different (0-1)."""
    from PIL import ImageChops
    d = ImageChops.difference(a.resize((320, 180)), b.resize((320, 180))).convert("L").point(lambda v: 255 if v > 18 else 0)
    return d.histogram()[255] / (320 * 180)


def blank(img):
    lo_hi = img.resize((320, 180)).getextrema()
    return all(hi - lo < 12 for lo, hi in lo_hi)


def buttons(page):
    """Visible buttons that stay on this page: [(handle, words)]."""
    out = []
    for h in page.query_selector_all("button, [role=button], input[type=button], input[type=submit], [onclick], .btn, a[href^='#']")[:60]:
        try:
            if h.is_visible() and h.is_enabled():
                out.append((h, (h.inner_text() or h.get_attribute("value") or h.get_attribute("aria-label") or "").strip()))
        except Exception:
            pass
    return out


def press(h):
    try:
        h.click(timeout=1500)
        return True
    except Exception:
        return False


def play(page, note):
    """Start the game and play badly for some seconds. Returns pictures taken on the way."""
    shots = []
    start = next((h for h, words in buttons(page) if START.search(words)), None)
    if not (start and press(start)):
        page.mouse.click(640, 360)
        page.keyboard.press("Enter")
        page.keyboard.press("Space")
    page.wait_for_timeout(500)
    shots.append(look(page))
    keys = ["ArrowRight", "ArrowUp", "Space", "ArrowLeft", "ArrowDown", "KeyD", "KeyW", "KeyA", "KeyS"]
    for i, k in enumerate(keys + keys[:5]):
        page.keyboard.down(k)
        page.mouse.move(200 + (i * 173) % 880, 150 + (i * 97) % 420)
        page.wait_for_timeout(260)
        page.keyboard.up(k)
        if i % 3 == 2:
            page.mouse.click(200 + (i * 173) % 880, 150 + (i * 97) % 420)
        if i in (3, 8, 13):
            shots.append(look(page))
    note["changed_while_playing"] = round(max([changed(a, b) for a, b in zip(shots, shots[1:])] + [0]), 4)
    return shots


def use(page, note):
    """A website or app: fill the boxes, press the buttons."""
    for h in page.query_selector_all("input, textarea, select")[:12]:
        try:
            if not h.is_visible() or not h.is_editable():
                continue
            kind = (h.get_attribute("type") or "text").lower()
            tag = h.evaluate("e => e.tagName")
            if tag == "SELECT":
                h.evaluate("e => { if (e.options.length > 1) { e.selectedIndex = 1; e.dispatchEvent(new Event('change', {bubbles: true})) } }")
            elif kind in ("checkbox", "radio"):
                h.check(timeout=800)
            elif kind in ("text", "search", "textarea", "number", "email", "tel", "url", "date", "time"):
                h.fill({"number": "12", "email": "test@example.com", "tel": "0591234567", "url": "https://example.com", "date": "2027-01-15",
                        "time": "10:30"}.get(kind, "Test 12"), timeout=800)
        except Exception:
            pass
    shots, pressed = [look(page)], 0
    for i in range(10):
        now = buttons(page)
        if i >= len(now):
            break
        pressed += press(now[i][0])
        page.wait_for_timeout(200)
    shots.append(look(page))
    note["buttons_pressed"] = pressed
    page.set_viewport_size({"width": 390, "height": 800})
    page.wait_for_timeout(300)
    wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
    if wide > 8:
        note["warnings"].append(f"On a phone (390 px wide) the page is {wide} px too wide and scrolls sideways.")
    return shots


def main(path, kind, channel):
    from playwright.sync_api import sync_playwright
    errors, note = [], {"warnings": [], "tests": []}

    def bad(text):
        text = re.sub(r"\s+", " ", str(text))[:400]
        if text not in errors and "favicon" not in text:
            errors.append(text)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel, headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                                                          "--autoplay-policy=no-user-gesture-required", "--mute-audio"])

        def fresh():
            page = browser.new_context(viewport={"width": 1280, "height": 720}).new_page()
            page.on("pageerror", lambda e: bad(f"JavaScript error: {e.message} {(getattr(e, 'stack', '') or '')[:200]}"))
            page.on("console", lambda m: bad(f"Console error: {m.text}") if m.type == "error" else None)
            page.on("dialog", lambda d: (note["warnings"].append(f"It uses a browser pop-up ({d.type}); use an own panel in the page."), d.dismiss()))
            page.on("request", lambda r: bad(f"It loads {r.url[:120]} from the internet; everything must be inside the file.")
                    if r.url.startswith("http") and r.resource_type in ("script", "stylesheet", "font") else None)
            page.goto(pathlib.Path(path).resolve().as_uri(), wait_until="load", timeout=20000)
            page.wait_for_timeout(900)
            return page
        page = fresh()
        print("@@AT the page while it was only open", flush=True)
        first = look(page)
        words = page.evaluate("document.body ? document.body.innerText : ''").strip()
        if blank(first) and not words:
            bad("The page is empty: nothing is drawn.")
        print("@@AT the page while it was being used", flush=True)
        shots = [first] + (play if kind == "game" else use)(page, note)
        page.evaluate("1 + 1")
        if kind == "game":
            if note["changed_while_playing"] < 0.0005 and changed(first, shots[-1]) < 0.002:
                bad("Nothing on the screen changed after starting the game and pressing arrow keys, WASD, Space and the mouse.")
            if blank(shots[-1]) and not page.evaluate("document.body.innerText").strip():
                bad("The game screen is empty after starting.")
        print("@@AT its selfTest()", flush=True)
        page = fresh()
        try:
            r = page.evaluate("""async () => { if (typeof window.selfTest !== 'function') return null;
                const r = await window.selfTest(); return (Array.isArray(r) ? r : []).map(t => ({name: String(t.name), ok: !!t.ok, info: String(t.info ?? '')})) }""")
            if r is None:
                note["warnings"].append("window.selfTest is missing.")
            note["tests"] = r or []
            for t in note["tests"]:
                if not t["ok"]:
                    bad(f"selfTest failed: {t['name']} ({t['info'][:160]})")
        except Exception as e:
            bad(f"selfTest crashed: {e}")
        browser.close()
    keep = [shots[0], shots[len(shots) // 2], shots[-1]]
    print("@@RESULT " + json.dumps({"errors": errors[:12], "shots": [jpeg(s) for s in keep], **note}), flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(*sys.argv[1:4])
    os._exit(0)
