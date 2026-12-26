"""Gmail and Google Drive through Google's official APIs.

One-time setup (free, about 10 minutes) - see SETUP_GOOGLE.md:
  1. Google Cloud Console -> new project -> enable "Gmail API" and "Google Drive API".
  2. OAuth consent screen: External, add yourself as a test user.
  3. Credentials -> Create OAuth client ID -> "Desktop app" -> download JSON ->
     save it as <jarvis>\\data\\google_credentials.json
  4. Say "connect my Google account": a browser opens once for you to log in.

The login token is stored ENCRYPTED with Windows DPAPI (only your Windows account can read it) in
data\\google_token.bin. Reading mail and Drive is SAFE; sending email is DANGEROUS (you see the whole email first)."""
import base64, json, os, re
from email.mime.text import MIMEText
from core import config
from core.config import ROOT
from core.permissions import CONFIRM, DANGEROUS
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
N = lambda d: {"type": "number", "description": d}
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.send",
          "https://www.googleapis.com/auth/drive.readonly",
          "https://www.googleapis.com/auth/youtube.upload",         # upload to HIS channel (always asks first)
          "https://www.googleapis.com/auth/youtube.readonly"]       # his channel's videos and numbers
TOKEN = os.path.join(ROOT, "data", "google_token.bin")
_services = {}


def _creds_file():
    return config.get("google.credentials_file", os.path.join(ROOT, "data", "google_credentials.json"))


def _save_token(creds):
    import win32crypt
    blob = win32crypt.CryptProtectData(creds.to_json().encode(), "jarvis-google", None, None, None, 0)
    os.makedirs(os.path.dirname(TOKEN), exist_ok=True)
    with open(TOKEN, "wb") as f:
        f.write(blob)


def _load_token():
    import win32crypt
    from google.oauth2.credentials import Credentials
    if not os.path.isfile(TOKEN):
        return None
    with open(TOKEN, "rb") as f:
        _, data = win32crypt.CryptUnprotectData(f.read(), None, None, None, 0)
    return Credentials.from_authorized_user_info(json.loads(data.decode()), SCOPES)


def _creds(interactive=False):
    from google.auth.transport.requests import Request
    creds = _load_token()
    if creds and not creds.has_scopes(SCOPES):
        if not interactive:                     # an older login without YouTube: connect once more
            raise ToolError("The Google login is from before YouTube was added. He needs to say 'connect my Google "
                            "account' once more to allow YouTube uploads.")
        creds = None
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_token(creds)
            return creds
        except Exception:
            creds = None
    if not interactive:
        raise ToolError("Google is not connected yet. He needs to say 'connect my Google account' "
                        "(after the one-time setup in SETUP_GOOGLE.md).")
    if not os.path.isfile(_creds_file()):
        raise ToolError(f"the Google setup file is missing: {_creds_file()}. Follow SETUP_GOOGLE.md to create it (free).")
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(_creds_file(), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=300,
                                  authorization_prompt_message="", success_message="Jarvis is connected. You can close this tab.")
    _save_token(creds)
    return creds


def _svc(name, version):
    if name not in _services:
        from googleapiclient.discovery import build
        _services[name] = build(name, version, credentials=_creds(), cache_discovery=False)
    return _services[name]


@tool("connect_google", "Connect his Google account (Gmail, Drive and his YouTube channel) once: opens a browser "
      "window for him to log in.",
      risk=CONFIRM, describe=lambda a: "open a browser window so you can log in to Google for Gmail, Drive and YouTube")
def connect_google():
    creds = _creds(interactive=True)
    _services.clear()
    from googleapiclient.discovery import build
    me = build("gmail", "v1", credentials=creds, cache_discovery=False).users().getProfile(userId="me").execute()
    return f"Connected to Google as {me.get('emailAddress')}. The login is saved encrypted on this PC."


def _header(msg, name):
    for h in msg.get("payload", {}).get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _body(payload):
    """Plain-text body of a message (falls back to HTML with tags removed)."""
    def walk(p):
        if p.get("mimeType") == "text/plain" and p.get("body", {}).get("data"):
            return base64.urlsafe_b64decode(p["body"]["data"]).decode("utf-8", "replace")
        for part in p.get("parts", []) or []:
            t = walk(part)
            if t:
                return t
        return ""
    text = walk(payload)
    if not text:
        def walk_html(p):
            if p.get("mimeType") == "text/html" and p.get("body", {}).get("data"):
                return base64.urlsafe_b64decode(p["body"]["data"]).decode("utf-8", "replace")
            for part in p.get("parts", []) or []:
                t = walk_html(part)
                if t:
                    return t
            return ""
        import html as h
        text = h.unescape(re.sub(r"<[^>]+>", " ", walk_html(payload)))
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", text)).strip()


@tool("check_email", "Check his Gmail: newest messages matching a Gmail search (default: unread in the inbox). "
      "Returns sender, subject, date, a short preview and an id for read_email.",
      {"query": S("Gmail search, e.g. 'is:unread', 'from:amazon', 'newer_than:2d'"), "max_results": N("default 8")},
      required=[], untrusted=True)
def check_email(query="is:unread in:inbox", max_results=8):
    g = _svc("gmail", "v1")
    res = g.users().messages().list(userId="me", q=query or "in:inbox", maxResults=int(min(max_results or 8, 25))).execute()
    ids = [m["id"] for m in res.get("messages", [])]
    if not ids:
        return f"No emails match '{query}'."
    lines = []
    for mid in ids:
        m = g.users().messages().get(userId="me", id=mid, format="metadata",
                                     metadataHeaders=["From", "Subject", "Date"]).execute()
        lines.append(f"id {mid} | from {_header(m, 'From')[:60]} | {_header(m, 'Subject')[:100]} | "
                     f"{_header(m, 'Date')[:22]} | {m.get('snippet', '')[:140]}")
    total = res.get("resultSizeEstimate", len(ids))
    return f"{len(ids)} shown (about {total} match '{query}'):\n" + "\n".join(lines)


# what makes an email matter (English and Arabic); marketing words push it down
_URGENT = re.compile(r"(?i)\b(security alert|sign-?in attempt|new sign-?in|password|verify|verification code|suspended|"
                     r"suspension|disabled|locked|out of credits|payment (failed|declined|due)|overdue|past due|invoice|"
                     r"bill|receipt|refund|deadline|due (date|today|tomorrow)|expir(e|es|ed|ing)|action required|"
                     r"urgent|important|interview|offer|contract|exam|grade|school|university|teacher|homework|"
                     r"assignment|meeting|appointment|reservation|booking|flight|delivery|delivered|order|"
                     r"renewal|cancel(l)?ed|warning|final notice)\b|"
                     r"عاجل|مهم|موعد|فاتورة|دفع|كلمة المرور|تحقق|امتحان|مدرسة|جامعة|اجتماع|مقابلة|تعليق الحساب|انتهاء")
_PROMO = re.compile(r"(?i)\b(sale|% off|\d+% |deal|deals|discount|coupon|promo|newsletter|webinar|digest|weekly|"
                    r"recommended|new arrivals|limited time|black friday|free trial|unsubscribe|season pass|"
                    r"watch now|trending|you might like|notification)\b")


def rank_email(subject, sender, snippet, labels, known_senders=()):
    """A score and the reasons for it. Higher = more likely something he should not miss."""
    score, why = 0, []
    text = f"{subject} {snippet}"
    if "IMPORTANT" in labels:
        score += 2; why.append("Gmail marked it important")
    if "STARRED" in labels:
        score += 2; why.append("starred")
    if "CATEGORY_PERSONAL" in labels or not any(l.startswith("CATEGORY_") for l in labels):
        score += 1
    if any(l in labels for l in ("CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS")):
        score -= 3
    hits = sorted({m.group(0).lower() for m in _URGENT.finditer(text)})
    if hits:
        score += 2 + min(2, len(hits) - 1); why.append("mentions " + ", ".join(hits[:3]))
    if _PROMO.search(text):
        score -= 2
    addr = (re.search(r"<([^>]+)>", sender) or re.search(r"(\S+@\S+)", sender) or [None, sender])[1].lower()
    if addr in known_senders:
        score += 3; why.append("from someone you have written to")
    elif re.search(r"no-?reply|noreply|notifications?@|news(letter)?@|marketing|mailer", addr):
        score -= 1
    return score, why


@tool("important_emails",
      "Find the emails he should not miss: looks through his unread mail of the last days (not just the newest 5), "
      "skips promotions and social, and ranks by what matters (security, payments, school, deadlines, people he "
      "writes to, Gmail's own 'important'). Use for 'did I miss anything important', 'any important emails'.",
      {"days": N("how many days back, default 7"), "max_results": N("how many to return, default 5")},
      required=[], untrusted=True)
def important_emails(days=7, max_results=5):
    g = _svc("gmail", "v1")
    days = int(max(1, min(60, days or 7)))
    q = f"is:unread newer_than:{days}d -in:spam -in:trash"
    res = g.users().messages().list(userId="me", q=q, maxResults=40).execute()
    ids, more = [m["id"] for m in res.get("messages", [])], bool(res.get("nextPageToken"))
    if more:                                         # more than one page: also what Gmail itself calls important or he marked, however old in this time
        res = g.users().messages().list(userId="me", q=q + " {is:important is:starred}", maxResults=40).execute()
        ids = list(dict.fromkeys(ids + [m["id"] for m in res.get("messages", [])]))
    rest = " There are more unread ones: I read the newest 40 and those Gmail calls important." if more else ""
    if not ids:
        return f"No unread emails in the last {days} days."
    msgs = []
    for mid in ids:
        m = g.users().messages().get(userId="me", id=mid, format="metadata",
                                     metadataHeaders=["From", "Subject", "Date"]).execute()
        msgs.append(m)
    senders = {}
    for m in msgs:
        frm = _header(m, "From")
        addr = (re.search(r"<([^>]+)>", frm) or re.search(r"(\S+@\S+)", frm) or [None, frm])[1].lower()
        senders.setdefault(addr, 0)
    known = set()
    for addr in [a for a in senders if "@" in a and not re.search(r"no-?reply|noreply|notification", a)][:12]:
        try:                                         # someone he has emailed himself counts for more
            r = g.users().messages().list(userId="me", q=f"in:sent to:{addr}", maxResults=1).execute()
            if r.get("messages"):
                known.add(addr)
        except Exception:
            pass
    ranked = []
    for m in msgs:
        subj, frm = _header(m, "Subject"), _header(m, "From")
        score, why = rank_email(subj, frm, m.get("snippet", ""), m.get("labelIds", []), known)
        ranked.append((score, m, why))
    ranked.sort(key=lambda x: -x[0])
    top = [r for r in ranked if r[0] >= 2][:int(max_results or 5)]
    skipped = len(ranked) - len(top)
    if not top:
        return (f"Nothing looks important among {len(ranked)} unread emails of the last {days} days "
                "(promotions, social and notifications only)." + rest)
    lines = [f"id {m['id']} | from {_header(m, 'From')[:60]} | {_header(m, 'Subject')[:100]} | "
             f"{_header(m, 'Date')[:16]} | why: {'; '.join(why) or 'personal'} | {m.get('snippet', '')[:120]}"
             for _, m, why in top]
    return (f"{len(top)} that look important (of {len(ranked)} unread in {days} days; {skipped} others are "
            f"promotions, social or routine notices).{rest}\n" + "\n".join(lines))


@tool("read_email", "Read one email in full by its id (from check_email).", {"message_id": S("the id")}, untrusted=True)
def read_email(message_id):
    m = _svc("gmail", "v1").users().messages().get(userId="me", id=message_id, format="full").execute()
    return (f"From: {_header(m, 'From')}\nTo: {_header(m, 'To')}\nDate: {_header(m, 'Date')}\n"
            f"Subject: {_header(m, 'Subject')}\n\n{_body(m.get('payload', {}))[:8000]}")


def _email_text(a):
    return f"To: {a.get('to')}\nSubject: {a.get('subject')}\n\n{a.get('body')}"


@tool("send_email", "Send an email from his Gmail. He sees the whole email and must approve.",
      {"to": S("recipient address"), "subject": S("subject"), "body": S("plain text body")}, risk=DANGEROUS,
      describe=lambda a: f"send an email to {a.get('to')} with the subject '{a.get('subject')}'", details=_email_text)
def send_email(to, subject, body):
    if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", to.strip()):
        raise ToolError(f"'{to}' is not one valid email address")
    msg = MIMEText(body, "plain", "utf-8")
    msg["to"], msg["subject"] = to.strip(), subject
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    sent = _svc("gmail", "v1").users().messages().send(userId="me", body={"raw": raw}).execute()
    check = _svc("gmail", "v1").users().messages().get(userId="me", id=sent["id"], format="minimal").execute()
    ok = "SENT" in check.get("labelIds", [])
    return f"Email sent to {to}." + (" Verified: it is in the Sent folder." if ok else " (could not confirm it in Sent yet)")


@tool("check_drive", "List files in his Google Drive: recent ones, or those whose name/content matches a search.",
      {"search": S("words to look for (optional)"), "max_results": N("default 10")}, required=[], untrusted=True)
def check_drive(search="", max_results=10):
    q = "trashed = false"
    if search:
        s = search.replace("'", "\\'")
        q += f" and (name contains '{s}' or fullText contains '{s}')"
    res = _svc("drive", "v3").files().list(q=q, pageSize=int(min(max_results or 10, 50)), orderBy="modifiedTime desc",
                                           fields="files(id,name,mimeType,modifiedTime,size)").execute()
    files = res.get("files", [])
    if not files:
        return "No Drive files found" + (f" for '{search}'." if search else ".")
    return "\n".join(f"id {f['id']} | {f['name']} | {f['mimeType'].split('.')[-1].split('/')[-1]} | "
                     f"modified {f.get('modifiedTime', '')[:10]}" for f in files)


@tool("read_drive_file", "Read the text of a Google Drive file by id (Docs, Sheets as CSV, Slides, text files).",
      {"file_id": S("the id from check_drive")}, untrusted=True)
def read_drive_file(file_id):
    d = _svc("drive", "v3")
    meta = d.files().get(fileId=file_id, fields="name,mimeType,size").execute()
    mt = meta["mimeType"]
    exports = {"application/vnd.google-apps.document": "text/plain",
               "application/vnd.google-apps.spreadsheet": "text/csv",
               "application/vnd.google-apps.presentation": "text/plain"}
    if mt in exports:
        data = d.files().export(fileId=file_id, mimeType=exports[mt]).execute()
    elif mt.startswith("text/") or mt in ("application/json", "application/csv"):
        data = d.files().get_media(fileId=file_id).execute()
    else:
        return f"{meta['name']} is a {mt} file; I can only read documents, sheets, slides and text files."
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
    return f"{meta['name']}:\n{text[:10000]}"
