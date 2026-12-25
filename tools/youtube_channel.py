"""His YouTube channel through Google's official YouTube Data API (free): upload a video, see his channel and videos.

Uses the same Google login as Gmail (connect_google). Uploading is DANGEROUS: he sees the file, title, description and
privacy, and must say "yes confirm" for every upload. Videos go up as PRIVATE unless he says otherwise.
Google: uploads from a personal (unverified) API project may be locked to private until Google audits the project;
Jarvis reads the real status back after the upload and tells him if that happened (he can then make it public in
YouTube Studio, or ask Google for the free audit)."""
import datetime, glob, os, re, time
from core import events
from core.permissions import DANGEROUS
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
B = lambda d: {"type": "boolean", "description": d}
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv", ".3gp", ".mpeg", ".mpg")
PRIVACY = ("private", "unlisted", "public")
_svc_cache = {}


def size_text(n):
    return f"{n / 2 ** 30:.1f} GB" if n >= 2 ** 30 else f"{n / 2 ** 20:.0f} MB" if n >= 2 ** 20 else f"{max(1, n // 1024)} KB"


def _yt():
    if "yt" not in _svc_cache:
        from googleapiclient.discovery import build
        from tools import google_tools
        _svc_cache["yt"] = build("youtube", "v3", credentials=google_tools._creds(), cache_discovery=False)
    return _svc_cache["yt"]


def find_video(ref):
    """A path, or 'latest' / 'newest' = the newest video in Videos, Desktop, Downloads (and their subfolders 2 deep)."""
    ref = str(ref or "").strip().strip('"')
    if ref and os.path.isfile(os.path.expandvars(os.path.expanduser(ref))):
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(ref)))
        if not p.lower().endswith(VIDEO_EXT):
            raise ToolError(f"{os.path.basename(p)} is not a video file.")
        return p
    if ref.lower() in ("", "latest", "newest", "last", "my latest video", "the latest video"):
        home = os.path.expanduser("~")
        found = []
        for d in ("Videos", "Desktop", "Downloads", os.path.join("Videos", "Captures")):
            for depth in ("*", os.path.join("*", "*"), os.path.join("*", "*", "*")):
                found += [f for f in glob.glob(os.path.join(home, d, depth)) if f.lower().endswith(VIDEO_EXT)]
        if not found:
            raise ToolError("I found no video in your Videos, Desktop or Downloads folders.")
        return max(found, key=os.path.getmtime)
    raise ToolError(f"I cannot find the video '{ref}'. Give the full path, or use find_files first.")


def _check_meta(title, description, tags, privacy):
    title = (title or "").strip()
    if not title:
        raise ToolError("The video needs a title.")
    if len(title) > 100 or "<" in title or ">" in title:
        raise ToolError("YouTube titles are at most 100 characters, without < or >.")
    if len(description or "") > 5000 or "<" in (description or "") or ">" in (description or ""):
        raise ToolError("YouTube descriptions are at most 5000 characters, without < or >.")
    tag_list = [t.strip() for t in re.split(r"[,#]", tags or "") if t.strip()]
    if sum(len(t) + (2 if " " in t else 0) for t in tag_list) + max(0, len(tag_list) - 1) > 500:
        raise ToolError("All tags together must be under 500 characters.")
    if privacy not in PRIVACY:
        raise ToolError("Privacy must be private, unlisted or public.")
    return title, tag_list


def _publish_time(publish_at):
    """'2026-12-25 18:00' (his local time) -> RFC 3339 UTC, must be in the future."""
    if not publish_at:
        return None
    try:
        local = datetime.datetime.fromisoformat(str(publish_at).strip().replace("T", " "))
    except ValueError:
        raise ToolError("Give the publish time like 2026-12-25 18:00.")
    if local.tzinfo is None:
        local = local.astimezone()
    if local <= datetime.datetime.now().astimezone() + datetime.timedelta(minutes=15):
        raise ToolError("The publish time must be at least 15 minutes from now.")
    return local.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _describe(a):
    try:
        f = find_video(a.get("file"))
        name = f"{os.path.basename(f)} ({size_text(os.path.getsize(f))})"
    except Exception:
        name = a.get("file") or "latest video"
    when = f", goes public {a['publish_at']}" if a.get("publish_at") else ""
    return f"upload {name} to YouTube as '{a.get('title')}' ({a.get('privacy') or 'private'}{when})"


def _details(a):
    return (f"File: {_describe(a)}\nTitle: {a.get('title')}\nPrivacy: {a.get('privacy') or 'private'}\n"
            f"Tags: {a.get('tags') or '-'}\nMade for kids: {'yes' if a.get('made_for_kids') else 'no'}\n"
            f"Description:\n{a.get('description') or '-'}")


def upload(path, body, chunk=8 * 2 ** 20, progress=None, service=None, retries=6):
    """Resumable upload; retries network errors and YouTube 5xx with growing waits. Returns the API response."""
    from googleapiclient.http import MediaFileUpload
    from googleapiclient.errors import HttpError
    media = MediaFileUpload(path, chunksize=chunk, resumable=True)
    req = (service or _yt()).videos().insert(part="snippet,status", body=body, media_body=media)
    resp, fails = None, 0
    while resp is None:
        try:
            status, resp = req.next_chunk()
            fails = 0
            if status and progress:
                progress(status.progress())
        except HttpError as e:
            code = getattr(e, "status_code", None) or getattr(getattr(e, "resp", None), "status", 0)
            if int(code or 0) in (500, 502, 503, 504) and fails < retries:
                fails += 1
                time.sleep(min(60, 2 ** fails))
                continue
            reason = str(e)
            if "quotaExceeded" in reason or "uploadLimitExceeded" in reason:
                raise ToolError("YouTube's daily upload limit for this account or project is reached. Try again "
                                "tomorrow (it resets at midnight Pacific time).")
            raise ToolError(f"YouTube refused the upload: {reason[:200]}")
        except (ConnectionError, TimeoutError, OSError) as e:
            if fails < retries:
                fails += 1
                time.sleep(min(60, 2 ** fails))
                continue
            raise ToolError(f"The connection kept failing during the upload ({e.__class__.__name__}).")
    return resp


@tool("youtube_upload", "Upload a video file to HIS YouTube channel (official API). He must approve each upload. "
      "Use privacy 'private' unless he clearly says public or unlisted. Ask for a title if he gave none.",
      {"file": S("full path of the video, or 'latest' for his newest video in Videos/Desktop/Downloads"),
       "title": S("video title (max 100 characters)"), "description": S("video description"),
       "tags": S("tags, comma separated"), "privacy": S("private (default), unlisted or public"),
       "publish_at": S("schedule: his local time like 2026-12-25 18:00 (the video stays private until then)"),
       "made_for_kids": B("true only if the video is made for children (YouTube requires the answer)")},
      risk=DANGEROUS, required=["file", "title"], describe=_describe, details=_details)
def youtube_upload(file, title, description="", tags="", privacy="private", publish_at="", made_for_kids=False):
    path = find_video(file)
    privacy = (privacy or "private").lower().strip()
    title, tag_list = _check_meta(title, description, tags, privacy)
    when = _publish_time(publish_at)
    size = os.path.getsize(path)
    if size > 256 * 2 ** 30:
        raise ToolError("YouTube accepts files up to 256 GB.")
    status = {"privacyStatus": "private" if when else privacy, "selfDeclaredMadeForKids": bool(made_for_kids)}
    if when:
        status["publishAt"] = when
    body = {"snippet": {"title": title, "description": description or "", "tags": tag_list, "categoryId": "22"},
            "status": status}
    t0 = time.time()

    shown = [-1]

    def prog(p):                              # a line in the window's log every 10%
        step = int(p * 10)
        if step > shown[0]:
            shown[0] = step
            events.emit("tool_start", name="youtube_upload", args=f"{p:.0%} sent")
    resp = upload(path, body, progress=prog)
    vid = resp.get("id")
    got = (resp.get("status") or {}).get("privacyStatus", "?")
    try:                                      # read the real state back: never claim what YouTube did not do
        item = _yt().videos().list(part="status", id=vid).execute()["items"][0]["status"]
        got = item.get("privacyStatus", got)
    except Exception:
        pass
    out = (f"Uploaded {os.path.basename(path)} ({size_text(size)}, {time.time() - t0:.0f} s) as '{title}'. "
           f"It is {got.upper()} now: https://youtu.be/{vid} (edit: https://studio.youtube.com/video/{vid}/edit).")
    wanted = "private" if when else privacy
    if wanted != "private" and got == "private":
        out += (" YouTube kept it PRIVATE: uploads from a personal API project are locked to private until Google "
                "audits the project. Make it public in YouTube Studio, or apply for the free audit "
                "(support.google.com/youtube/contact/yt_api_form).")
    elif when:
        out += f" It becomes public at {publish_at} (your time)."
    return out


@tool("youtube_channel", "His YouTube channel: name, subscribers, total views, number of videos.", {})
def youtube_channel():
    r = _yt().channels().list(part="snippet,statistics", mine=True).execute()
    if not r.get("items"):
        raise ToolError("This Google account has no YouTube channel yet.")
    c = r["items"][0]
    st = c["statistics"]
    subs = "hidden" if st.get("hiddenSubscriberCount") else f"{int(st.get('subscriberCount', 0)):,}"
    return (f"{c['snippet']['title']}: {subs} subscribers, {int(st.get('viewCount', 0)):,} views, "
            f"{int(st.get('videoCount', 0))} videos.")


@tool("youtube_my_videos", "His most recent YouTube uploads with views, likes, comments and privacy.",
      {"limit": {"type": "integer", "description": "how many (default 5, max 25)"}})
def youtube_my_videos(limit=5):
    yt = _yt()
    ch = yt.channels().list(part="contentDetails", mine=True).execute().get("items")
    if not ch:
        raise ToolError("This Google account has no YouTube channel yet.")
    uploads = ch[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=uploads,
                                    maxResults=max(1, min(25, int(limit or 5)))).execute().get("items", [])
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return "No videos on the channel yet."
    vids = yt.videos().list(part="snippet,statistics,status", id=",".join(ids)).execute().get("items", [])
    lines = []
    for v in vids:
        s = v.get("statistics", {})
        lines.append(f"{v['snippet']['publishedAt'][:10]} {v['snippet']['title']} ({v['status']['privacyStatus']}): "
                     f"{int(s.get('viewCount', 0)):,} views, {int(s.get('likeCount', 0)):,} likes, "
                     f"{int(s.get('commentCount', 0)):,} comments - https://youtu.be/{v['id']}")
    return "\n".join(lines)
