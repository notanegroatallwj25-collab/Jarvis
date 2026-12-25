"""Get a video ready to post on TikTok, Instagram, Facebook or X: he presses Post himself.

Why not post automatically: TikTok's posting API needs a developer app that TikTok reviews; until then every post is
private-only and the account itself must be private. Instagram and Facebook need a Business/Creator account linked to
a Facebook page plus Meta app review. Driving their websites with a robot breaks their rules and can get the account
locked. So Jarvis does everything up to the last click, the same way every time:
opens the platform's upload page in his normal browser (where he is logged in), shows the video selected in Explorer
(drag it into the page) and puts the caption + hashtags on the clipboard (Ctrl+V in the caption box)."""
import os, subprocess, time, webbrowser
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
PAGES = {"tiktok": "https://www.tiktok.com/tiktokstudio/upload",
         "instagram": "https://www.instagram.com/",           # then the + (Create) button
         "facebook": "https://www.facebook.com/reels/create",
         "x": "https://x.com/compose/post"}
LIMITS = {"tiktok": 4000, "instagram": 2200, "facebook": 2200, "x": 280}
HOW = {"tiktok": "drag the video into the upload box",
       "instagram": "press + (Create) on the left, then drag the video in",
       "facebook": "drag the video into the Reels box",
       "x": "drag the video into the post box"}
ALIASES = {"tik tok": "tiktok", "tt": "tiktok", "ig": "instagram", "insta": "instagram", "fb": "facebook",
           "twitter": "x", "reels": "instagram"}


def set_clipboard(text):
    import win32clipboard
    for _ in range(10):
        try:
            win32clipboard.OpenClipboard(); break
        except Exception:
            time.sleep(0.1)
    else:
        raise ToolError("The clipboard is busy (another program holds it). Try again in a moment.")
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


def get_clipboard():
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


def caption_text(caption, hashtags):
    tags = [t.strip().lstrip("#") for t in (hashtags or "").replace(",", " ").split() if t.strip().lstrip("#")]
    return ((caption or "").strip() + ("\n\n" + " ".join("#" + t for t in tags) if tags else "")).strip()


def platform_of(name):
    p = ALIASES.get((name or "").strip().lower(), (name or "").strip().lower())
    if p not in PAGES:
        raise ToolError("I can get videos ready for TikTok, Instagram, Facebook or X. (YouTube uploads fully: "
                        "use youtube_upload.)")
    return p


@tool("prepare_social_post", "Get a video ready to post on TikTok, Instagram, Facebook or X: opens the upload page in "
      "his browser, shows the video selected in Explorer and copies the caption. He drags the video in and presses "
      "Post himself (these sites do not allow automatic posting for personal accounts). For YouTube use youtube_upload.",
      {"platform": S("tiktok, instagram, facebook or x"),
       "file": S("full path of the video, or 'latest' for his newest video"),
       "caption": S("the caption text"), "hashtags": S("hashtags, space or comma separated")},
      risk=CONFIRM, required=["platform", "file"],
      describe=lambda a: f"open the {a.get('platform')} upload page, show the video in Explorer and copy the caption")
def prepare_social_post(platform, file, caption="", hashtags=""):
    from tools.youtube_channel import find_video, size_text
    p = platform_of(platform)
    path = find_video(file)
    text = caption_text(caption, hashtags)
    if len(text) > LIMITS[p]:
        raise ToolError(f"The caption is {len(text)} characters; {p} allows {LIMITS[p]}. Make it shorter.")
    size = size_text(os.path.getsize(path))
    if text:
        set_clipboard(text)
    subprocess.Popen(["explorer", "/select,", path])
    time.sleep(0.6)
    webbrowser.open(PAGES[p])
    return (f"Ready for {p}: the upload page is opening in your browser and {os.path.basename(path)} ({size}) is "
            f"selected in Explorer. Log in if asked, {HOW[p]}"
            + (", then click the caption box and press Ctrl+V (the caption is copied)" if text else "")
            + ", and press Post. Nothing is posted until you do.")
