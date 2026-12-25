"""YouTube: find the best matching video and open it directly, then check that it really opened."""
import difflib, html, json, re, time, urllib.parse, webbrowser
import requests
from core.tool_registry import tool, ToolError

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}


def search_videos(query, n=5):
    """Return [(video_id, title, channel, length)] from YouTube's own results page (no API key needed)."""
    r = requests.get("https://www.youtube.com/results", params={"search_query": query, "hl": "en"}, headers=UA, timeout=15)
    r.raise_for_status()
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", r.text, re.S)
    out = []
    if m:
        try:
            data = json.loads(m.group(1))
            def walk(node):
                if isinstance(node, dict):
                    if "videoRenderer" in node:
                        v = node["videoRenderer"]
                        title = "".join(x.get("text", "") for x in v.get("title", {}).get("runs", []))
                        channel = "".join(x.get("text", "") for x in v.get("ownerText", {}).get("runs", []))
                        length = v.get("lengthText", {}).get("simpleText", "")
                        out.append((v.get("videoId"), title, channel, length))
                    for val in node.values():
                        walk(val)
                elif isinstance(node, list):
                    for val in node:
                        walk(val)
            walk(data)
        except ValueError:
            pass
    if not out:                                              # page layout changed: plain pattern search
        for vid, title in re.findall(r'"videoId":"([\w-]{11})".{0,400}?"title":\{"runs":\[\{"text":"(.*?)"', r.text, re.S):
            out.append((vid, html.unescape(title), "", ""))
    seen, unique = set(), []
    for v in out:
        if v[0] and v[0] not in seen:
            seen.add(v[0]); unique.append(v)
    return unique[:n]


def _foreground_title():
    try:
        import win32gui
        return win32gui.GetWindowText(win32gui.GetForegroundWindow())
    except Exception:
        return ""


def _verify(title, timeout=8):
    """Wait for a browser window whose title shows the video. Returns the window title or ''."""
    import pyautogui
    words = [w for w in re.findall(r"\w{4,}", title.lower())][:4]
    end = time.time() + timeout
    while time.time() < end:
        titles = [_foreground_title()] + [w.title for w in pyautogui.getAllWindows() if w.title]
        for t in titles:
            low = t.lower()
            if "youtube" in low and (not words or sum(w in low for w in words) >= min(2, len(words))):
                return t
        time.sleep(0.5)
    return ""


def _quick(result, lang):
    m = re.match(r"Playing '(.+?)' by .*? Confirmed", result)
    if not m:
        return None                     # not confirmed: let the brain look at the screen and decide
    title = re.sub(r"\s*[|(\[].*$", "", m.group(1)).strip() or m.group(1)
    return f"جاري تشغيل {title}." if lang == "ar" else f"Playing {title}, sir."


@tool("latest_youtube_video", "Open the newest video of a YouTube channel or creator (e.g. 'GothamChess', "
      "'MrBeast'). Use this for 'the latest / last / newest video of X' instead of searching.",
      {"channel": {"type": "string", "description": "channel or creator name, spelling corrected"},
       "shorts": {"type": "string", "enum": ["no", "yes"], "description": "allow Shorts (default no)"}},
      required=["channel"], screen=True, quick=lambda a, r, lang: _quick(r, lang))
def latest_youtube_video(channel, shorts="no"):
    try:
        ch = find_channel(channel)
        if not ch:
            raise ToolError(f"I could not find a YouTube channel called {channel}")
        vids = channel_latest(ch[0])
    except requests.RequestException as e:
        raise ToolError(f"could not reach YouTube: {e}")
    pick = next((v for v in vids if shorts == "yes" or not v[3]), vids[0] if vids else None)
    if not pick:
        raise ToolError(f"{ch[1]} has no public videos")
    vid, title, when, _ = pick
    webbrowser.open(f"https://www.youtube.com/watch?v={vid}")
    seen = _verify(title)
    if seen:
        return f"Playing '{title}' by {ch[1]} (uploaded {when}). Confirmed: the browser shows '{seen}'."
    return (f"Opened '{title}' by {ch[1]} (uploaded {when}), but I could not confirm it on screen yet "
            "(the browser window title did not show it within 8 seconds).")


@tool("find_youtube_videos", "Search YouTube and list the top videos (title, channel, length) WITHOUT opening any. "
      "Use it to choose the right video when the request is vague.", {"query": {"type": "string"}})
def find_youtube_videos(query):
    vids = search_videos(query, 6)
    if not vids:
        raise ToolError("YouTube returned no results")
    return " | ".join(f"{i + 1}. {t} - {c} {f'({l})' if l else ''} [id {v}]" for i, (v, t, c, l) in enumerate(vids))


def _words(t):
    return set(re.findall(r"[\w']+", t.lower())) - {"the", "a", "of", "and", "in", "on", "for", "with", "match",
                                                    "video", "full", "highlights", "official"}


def _best_match(query, vids):
    """YouTube's first result is not always what was asked for: pick the title sharing the most words with the
    request (the first result wins ties)."""
    want = _words(query)
    scored = [(len(want & _words(v[0] + " " + v[1])), -i, v) for i, v in enumerate(vids)]
    return max(scored)[2]


def find_channel(name):
    """(channel_id, channel name) of the YouTube channel best matching name, or None."""
    r = requests.get("https://www.youtube.com/results", params={"search_query": name, "sp": "EgIQAg==", "hl": "en"},
                     headers=UA, timeout=15)
    r.raise_for_status()
    found = re.findall(r'"channelRenderer":\{"channelId":"(UC[\w-]{22})","title":\{"simpleText":"(.*?)"', r.text)
    if not found:
        return None
    want = re.sub(r"\W", "", name.lower())
    best = max(found[:5], key=lambda c: difflib.SequenceMatcher(None, re.sub(r"\W", "", c[1].lower()), want).ratio())
    return best[0], html.unescape(best[1])


def channel_latest(channel_id, n=6):
    """Newest uploads of a channel from its public feed: [(video_id, title, published, is_short)]."""
    r = requests.get("https://www.youtube.com/feeds/videos.xml", params={"channel_id": channel_id}, headers=UA, timeout=15)
    r.raise_for_status()
    out = []
    for entry in re.findall(r"<entry>(.*?)</entry>", r.text, re.S)[:n]:
        vid = re.search(r"<yt:videoId>(.*?)</yt:videoId>", entry)
        title = re.search(r"<title>(.*?)</title>", entry, re.S)
        when = re.search(r"<published>(.*?)</published>", entry)
        link = re.search(r'<link rel="alternate" href="(.*?)"', entry)
        if vid and title:
            out.append((vid.group(1), html.unescape(title.group(1)), (when.group(1)[:10] if when else ""),
                        bool(link and "/shorts/" in link.group(1))))
    return out


@tool("play_youtube", "Play a YouTube video: searches YouTube with the best search words and opens the top video "
      "directly (or a given video id). Write the query with the corrected names (e.g. 'Carlos Tevez farewell match'). "
      "If he rejected a video or wants a specific one, call find_youtube_videos first and pass the chosen video's id. "
      "Never play a video that contains something he said he does NOT want: put those words in avoid.",
      {"query": {"type": "string", "description": "search words, or a video id from find_youtube_videos"},
       "avoid": {"type": "string", "description": "words the video must NOT have in its title or channel, comma "
                 "separated (what he said he does not want: 'not with Tevez' -> 'Tevez')"}}, screen=True,
      required=["query"], quick=lambda a, r, lang: _quick(r, lang))
def play_youtube(query, avoid=""):
    q = query.strip()
    # words he does not want: from avoid, and '-word' in the query
    bad = [w.strip().lower() for w in re.split(r"[,;]", avoid or "") if w.strip()]
    bad += [w[1:].lower() for w in re.findall(r"(?<!\S)-\w[\w']*", q)]
    q = re.sub(r"(?<!\S)-\w[\w']*", "", q).strip()
    for w in bad:                                   # never SEARCH for what he does not want ("Tevez" out of the words)
        q = re.sub(r"(?i)\b" + re.escape(w) + r"('s)?\b", " ", q)
    q = re.sub(r"\s+", " ", q).strip() or query.strip()
    if re.fullmatch(r"[\w-]{11}", q):
        vid, title, channel = q, q, ""
    else:
        try:
            vids = search_videos(q, 6)
        except requests.RequestException as e:
            raise ToolError(f"could not reach YouTube: {e}")
        if not vids:
            webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q))
            return f"Error: no video found directly, so I opened the YouTube search page for '{q}' instead."
        if bad:
            keep = [v for v in vids if not any(w in f"{v[1]} {v[2]}".lower() for w in bad)]
            if not keep:
                raise ToolError(f"every video found for '{q}' has {', '.join(bad)} in it. Try other search words "
                                "(find_youtube_videos) or tell him.")
            vids = keep
        vid, title, channel, _ = _best_match(q, vids)
    webbrowser.open(f"https://www.youtube.com/watch?v={vid}")
    seen = _verify(title)
    if seen:
        return f"Playing '{title}' by {channel or 'unknown channel'}. Confirmed: the browser shows '{seen}'."
    return (f"Opened '{title}' by {channel or 'unknown channel'}, but I could not confirm it is on screen yet "
            "(the browser window title did not show it within 8 seconds).")
