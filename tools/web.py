"""Internet research: search, read pages, download files (with permission). No API key needed."""
import html, os, re, urllib.parse
import requests
from core import permissions
from core.permissions import CONFIRM
from core.tool_registry import tool
from tools.files import alias_path

S = lambda d: {"type": "string", "description": d}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"}
BLOCKED_TYPES = (".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".scr", ".com", ".js", ".jar", ".reg", ".lnk")

def _strip_tags(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()

def _search_library(query, n):
    from ddgs import DDGS
    return [(r.get("title", ""), r.get("href", ""), r.get("body", "")) for r in DDGS().text(query, max_results=n)]

def _search_fallback(query, n):
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=UA, timeout=15)
    r.raise_for_status()
    links = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.S)
    results = []
    for i, (url, title) in enumerate(links[:n]):
        url = html.unescape(url)
        found = re.search(r"uddg=([^&]+)", url)
        if found: url = urllib.parse.unquote(found.group(1))
        results.append((_strip_tags(title), url, _strip_tags(snippets[i]) if i < len(snippets) else ""))
    return results

@tool("search_web", "Search the internet and get the top results (title, link, summary) as text.",
      {"query": S("search terms")}, untrusted=True)
def search_web(query):
    results = []
    try:
        results = _search_library(query, 6)
    except Exception:
        try:
            results = _search_fallback(query, 6)
        except requests.ConnectionError:
            return "No internet connection."
        except Exception as e:
            return f"Search failed: {e}"
    if not results:
        return "No results (the search service may be blocking requests right now)."
    return "\n".join(f"{i + 1}. {t} | {u} | {s[:250]}" for i, (t, u, s) in enumerate(results))

@tool("read_webpage", "Download a web page and return its readable text (first 6000 characters).",
      {"url": S("full link starting with http")}, untrusted=True)
def read_webpage(url):
    if not url.lower().startswith(("http://", "https://")):
        return "Only http and https links can be read."
    try:
        r = requests.get(url, headers=UA, timeout=20, stream=True)
        r.raise_for_status()
        kind = r.headers.get("content-type", "")
        if "html" not in kind and "text" not in kind:
            return f"That link is not a web page (type: {kind}). Use download_file if he wants the file."
        raw = r.raw.read(1_500_000, decode_content=True)
    except requests.ConnectionError:
        return "No internet connection, or the site is unreachable."
    except Exception as e:
        return f"Could not read the page: {e}"
    page = raw.decode(r.encoding or "utf-8", errors="replace")
    page = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", page)
    text = _strip_tags(page)
    return f"Source: {url}\n{text[:6000]}" if text else "The page had no readable text (it may need a real browser)."

@tool("download_file", "Download a file from the internet into the Downloads folder.",
      {"url": S("direct link to the file"), "filename": S("name to save it as, with extension")}, risk=CONFIRM,
      describe=lambda a: f"download {a.get('url')} as {a.get('filename')} into your Downloads folder")
def download_file(url, filename):
    if not url.lower().startswith(("http://", "https://")):
        return "Only http and https links can be downloaded."
    name = re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(filename.strip())) or "download.bin"
    if name.lower().endswith(BLOCKED_TYPES):
        return "I don't download programs or scripts. He should download and check those himself."
    path = os.path.join(alias_path("downloads"), name)
    if not permissions.path_allowed(path):
        return "The Downloads folder is not in the allowed folders in config.yaml."
    if os.path.exists(path):
        return f"{name} already exists in Downloads. Choose another name."
    try:
        with requests.get(url, headers=UA, timeout=30, stream=True) as r:
            r.raise_for_status()
            size = 0
            with open(path, "wb") as f:
                for chunk in r.iter_content(65536):
                    size += len(chunk)
                    if size > 300_000_000:
                        f.close(); os.remove(path)
                        return "Stopped: the file is larger than 300 MB."
                    f.write(chunk)
    except Exception as e:
        if os.path.exists(path): os.remove(path)
        return f"Download failed: {e}"
    return f"Saved {path} ({size / 1e6:.1f} MB)."