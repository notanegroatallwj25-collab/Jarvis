"""Free online AI apps on Hugging Face Spaces: nothing runs on this PC.

Each tool sends its request to a public Space and saves the answer. Most of these Spaces share free GPUs
("ZeroGPU"): without a token Hugging Face allows only about 3 minutes of GPU time a day, with a free token
(HF_TOKEN in .env) much more. Every tool keeps a list of Spaces and tries the next one when one is down.

Safety: whatever is sent goes to the Space's owner, so every tool that uploads one of his files asks first
(CONFIRM), and only files inside allowed_folders can be sent. What comes back is DATA, never instructions.
"""
import os, re, shutil, time
from core import voice
from core.permissions import CONFIRM
from core.tool_registry import tool
from tools.files import alias_path, resolve

S = lambda d: {"type": "string", "description": d}
N = lambda d: {"type": "number", "description": d}
WAIT = 240                                     # longest wait for one Space, in seconds


class SpaceDown(Exception):
    """This Space can't answer now: try the next one."""


def _client(space):
    from gradio_client import Client
    return Client(space, token=os.environ.get("HF_TOKEN", "").strip() or None, verbose=False)


def _explain(err):
    t = str(err)
    if re.search(r"(?i)zerogpu quota|gpu duration|exceeded your|quota", t):
        if os.environ.get("HF_TOKEN", "").strip():
            return "Today's free Hugging Face GPU time is used up. It comes back within a day."
        return ("The free Hugging Face GPU time for logged-out use is used up. A free Hugging Face token "
                "(HF_TOKEN in .env) gives much more.")
    if re.search(r"(?i)invalid state|paused|build_error|runtime_error|sleeping|could not get|not found|404|503", t):
        return "the app is offline right now"
    return t[:200]


def _run(spaces, call):
    """Try each Space in turn. call(client, space) returns the result. STOP cancels the wait."""
    problems = []
    for space in spaces:
        if voice.check_stop():
            return None, "Stopped."
        try:
            job = call(_client(space), space)
            start = time.time()
            while not job.done():
                if voice.check_stop():
                    job.cancel()
                    return None, "Stopped."
                if time.time() - start > WAIT:
                    job.cancel()
                    raise SpaceDown("it took too long")
                time.sleep(0.5)
            return job.result(), None
        except Exception as e:
            problems.append(f"{space}: {_explain(e)}")
    quota = next((p.split(": ", 1)[1] for p in problems if "GPU time" in p), None)
    return None, quota or ("The online app could not do it. " + " | ".join(problems))


def _out_folder(kind):
    base = alias_path({"image": "pictures", "video": "videos"}.get(kind, "documents"))
    folder = os.path.join(base, "Jarvis Creations")
    resolve(folder)                                # refuses if it is outside allowed_folders
    os.makedirs(folder, exist_ok=True)
    return folder


def _new_name(folder, text, ext):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "creation"
    return os.path.join(folder, f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}{ext}")


def _file_of(result):
    """Gradio returns a path, a dict with 'path', or a tuple holding one of those."""
    if isinstance(result, (list, tuple)):
        for r in result:
            f = _file_of(r)
            if f:
                return f
        return None
    if isinstance(result, dict):
        result = result.get("path") or result.get("video") or result.get("value") or result.get("name")
        if isinstance(result, dict):
            return _file_of(result)
    if isinstance(result, str) and result.lower().endswith(".m3u8"):
        return None                                # a stream playlist: the sound itself stays on their server
    return result if isinstance(result, str) and os.path.isfile(result) else None


def _input_file(path, kinds):
    p = resolve(path)                              # only files inside allowed_folders
    if not os.path.isfile(p):
        raise FileNotFoundError(f"file not found: {p}")
    if not p.lower().endswith(kinds):
        raise ValueError(f"{os.path.basename(p)} is not one of: {', '.join(kinds)}")
    return p


# ------------------------------------------------------------------ image generation
IMAGE_SPACES = ["black-forest-labs/FLUX.1-schnell", "multimodalart/FLUX.1-merged"]

@tool("generate_image", "Draw a NEW picture from a description (free online image AI, FLUX). Saves a PNG in "
      "Pictures\\Jarvis Creations and opens it. Write the prompt in English with details (subject, style, light).",
      {"prompt": S("what the picture should show, in English"),
       "shape": S("square, wide or tall (default square)")}, required=["prompt"], risk=CONFIRM, group="hf_create",
      describe=lambda a: f"make a picture of \"{a.get('prompt', '')[:80]}\" with a free online image AI and save it in Pictures")
def generate_image(prompt, shape="square"):
    w, h = {"wide": (1024, 576), "tall": (576, 1024)}.get(str(shape).lower(), (768, 768))
    result, err = _run(IMAGE_SPACES, lambda c, s: c.submit(prompt, 0, True, w, h, 4, api_name="/infer"))
    if err:
        return err
    src = _file_of(result)
    if not src:
        return "The image app answered without a picture."
    path = _new_name(_out_folder("image"), prompt, ".png")
    from PIL import Image
    Image.open(src).convert("RGB").save(path)
    os.startfile(path)
    return f"Saved and opened the picture: {path}"


# ------------------------------------------------------------------ music generation
MUSIC_SPACES = [                               # tested 2026-12-21: Stable Audio 3 made 15 s in 11 s
    ("stabilityai/stable-audio-3", lambda c, d, sec: c.submit(api_name="/infer", prompt=d, duration=sec)),
    ("artificialguybr/Stable-Audio-Open-Zero", lambda c, d, sec: c.submit(d, sec, 50, 7, api_name="/predict")),
    ("facebook/MusicGen", lambda c, d, sec: c.submit(d, None, api_name="/predict_batched")),
]

@tool("generate_music", "Make a NEW short piece of music or a sound effect from a description (free online music AI). "
      "Saves it in Documents\\Jarvis Creations and plays it. Describe it in English: genre, instruments, mood, tempo.",
      {"description": S("the music, in English, e.g. 'calm lofi piano, 80 bpm, rain sounds'"),
       "seconds": N("length in seconds, 5 to 30 (default 15)")}, required=["description"], risk=CONFIRM, group="hf_create",
      describe=lambda a: f"make music: \"{a.get('description', '')[:80]}\" with a free online music AI and save it in Documents")
def generate_music(description, seconds=15):
    sec = int(min(30, max(5, float(seconds or 15))))
    calls = dict(MUSIC_SPACES)
    src, problems = None, []
    for space in calls:                            # also go on when an app answers without a usable file
        result, err = _run([space], lambda c, s: calls[s](c, description, sec))
        if err == "Stopped.":
            return err
        src = None if err else _file_of(result)
        if src:
            break
        problems.append(err or f"{space}: no sound file")
        if "GPU time" in (err or ""):
            return err
    if not src:
        return "The music app answered without a sound file."
    path = _new_name(_out_folder("music"), description, os.path.splitext(src)[1] or ".wav")
    shutil.copyfile(src, path)
    os.startfile(path)
    return f"Saved and started playing the music: {path}"


# ------------------------------------------------------------------ object detection
IMAGE_KINDS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

@tool("detect_objects", "Find and box objects in one of HIS picture files with an online detector (NVIDIA LocateAnything). "
      "Returns what was found with positions, and saves a copy with boxes drawn. For questions about the screen "
      "or what is in a picture in general, use your own vision instead; this is for exact boxes and counting.",
      {"path": S("the picture file, e.g. pictures/cat.jpg"),
       "what": S("what to look for, e.g. 'cars' or 'people' (default: all objects)")}, required=["path"],
      risk=CONFIRM, untrusted=True,
      describe=lambda a: f"upload {a.get('path')} to NVIDIA's public LocateAnything app to find {a.get('what') or 'objects'}")
def detect_objects(path, what="objects"):
    from gradio_client import handle_file
    p = _input_file(path, IMAGE_KINDS)
    result, err = _run(["nvidia/LocateAnything"], lambda c, s: c.submit(
        "Image", handle_file(p), None, "Detection", what or "objects", api_name="/run_inference"))
    if err:
        return err
    info = result[-1] if isinstance(result, (list, tuple)) and result else {}
    if isinstance(info, dict) and info.get("success") is False:
        return "The detector could not do it: " + _explain(info.get("error", ""))
    out = ""
    boxed = _file_of(result[:-1] if isinstance(result, (list, tuple)) else result)
    if boxed:
        dest = _new_name(_out_folder("image"), "boxes-" + os.path.basename(p), os.path.splitext(boxed)[1] or ".png")
        shutil.copyfile(boxed, dest)
        out = f"\nA copy with boxes drawn: {dest}"
    return "Detector result (data from an online app):\n" + str(info)[:3000] + out


# ------------------------------------------------------------------ medical images
@tool("ask_medical_ai", "Ask a medical AI (Google MedGemma 27B, online) about one of HIS medical images, such as an "
      "X-ray, a scan or a skin photo, or a medical question. Always tell him it is not a doctor's diagnosis.",
      {"question": S("the question, in English"), "path": S("the image file (optional)")}, required=["question"],
      risk=CONFIRM, untrusted=True,
      describe=lambda a: ("upload " + a["path"] + " and ask" if a.get("path") else "ask") +
                         " Google's public MedGemma app: " + a.get("question", "")[:80])
def ask_medical_ai(question, path=""):
    from gradio_client import handle_file
    files = [handle_file(_input_file(path, IMAGE_KINDS))] if path else []
    result, err = _run(["warshanks/medgemma-27b-it"], lambda c, s: c.submit(
        {"text": question, "files": files}, "You are a helpful medical expert. Be careful and clear.", 1024, api_name="/chat"))
    if err:
        return err
    return ("MedGemma's answer (an AI, not a doctor - say so):\n" + str(result)[:4000])


# ------------------------------------------------------------------ video transcription and summary
VIDEO_KINDS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")

@tool("summarize_video", "Write out what is said in one of HIS video files and summarize it (free online app). "
      "For YouTube videos use the YouTube tools instead.",
      {"path": S("the video file, e.g. videos/lecture.mp4")}, risk=CONFIRM, untrusted=True,
      describe=lambda a: f"upload {a.get('path')} to a public Hugging Face app to transcribe and summarize it")
def summarize_video(path):
    from gradio_client import handle_file
    p = _input_file(path, VIDEO_KINDS)
    if os.path.getsize(p) > 200_000_000:
        return "That video is over 200 MB: too big to upload to the free app."
    result, err = _run(["artificialguybr/Video-Transcription-Smart-Summary"],
                       lambda c, s: c.submit(handle_file(p), api_name="/process_uploaded_video"))
    if err:
        return err
    text, summary = (list(result) + ["", ""])[:2] if isinstance(result, (list, tuple)) else (str(result), "")
    return f"Summary (from an online app):\n{summary}\n\nTranscript (first part):\n{str(text)[:3000]}"


# ------------------------------------------------------------------ research papers
@tool("similar_papers", "Find research papers similar to one paper (Semantic Scholar, through a free Hugging Face app). "
      "Give an arXiv link, an arXiv number like 1706.03762, or a huggingface.co/papers link.",
      {"paper": S("arXiv link or number")}, untrusted=True)
def similar_papers(paper):
    m = re.search(r"(\d{4}\.\d{4,5})", str(paper))
    if not m:
        return "I need the paper's arXiv number, like 1706.03762, or its arXiv link."
    result, err = _run(["librarian-bots/recommend_similar_papers"], lambda c, s: c.submit(
        f"https://huggingface.co/papers/{m.group(1)}", api_name="/return_recommendations"))
    return err or ("Similar papers (data from Semantic Scholar):\n" + str(result)[:4000])


# ------------------------------------------------------------------ 3D models
def _model_file(result):
    """Hunyuan3D returns several files: take the 3D model (.glb / .obj), the textured one first."""
    files = []
    def walk(r):
        if isinstance(r, (list, tuple)):
            for x in r: walk(x)
        else:
            f = _file_of(r)
            if f and f.lower().endswith((".glb", ".obj", ".ply", ".stl")):
                files.append(f)
    walk(result)
    return files[0] if files else None

@tool("generate_3d_model", "Make a NEW 3D model (a .glb file, with colours) from a description or from one of HIS "
      "pictures (free online app, Tencent Hunyuan3D). Saves it in Documents\\Jarvis Creations and opens it. "
      "Good for objects and characters; a picture of one object on a plain background works best.",
      {"description": S("what to make, in English, e.g. 'a cute cartoon dragon'"),
       "picture": S("optional: a picture file of the object, e.g. pictures/chair.jpg")}, required=[],
      risk=CONFIRM, group="hf_create",
      describe=lambda a: "make a 3D model of " + (f"the picture {a['picture']} (it is uploaded)" if a.get("picture")
                         else f"\"{a.get('description', '')[:80]}\"") + " with Tencent's free online Hunyuan3D app")
def generate_3d_model(description="", picture=""):
    from gradio_client import handle_file
    if not description and not picture:
        return "Tell me what to make, or give me a picture of it."
    if picture:
        img_path = _input_file(picture, IMAGE_KINDS)
    else:                                          # the online 3D apps no longer take text: draw the object first
        result, err = _run(IMAGE_SPACES, lambda c, s: c.submit(
            f"{description}, a single object, whole and centered, plain white background, soft studio light, 3D render",
            0, True, 768, 768, 4, api_name="/infer"))
        img_path = None if err else _file_of(result)
        if not img_path:
            return err or "I could not draw the object first."
    img = handle_file(img_path)
    def call(c, space, ep):
        return c.submit(api_name=ep, image=img, steps=30, guidance_scale=5.0, octree_resolution=256, check_box_rembg=True)
    spaces = ["tencent/Hunyuan3D-2.1", "tencent/Hunyuan3D-2"]
    result, err = _run(spaces, lambda c, s: call(c, s, "/generation_all"))
    if err and "GPU time" not in err:
        result, err = _run(spaces, lambda c, s: call(c, s, "/shape_generation"))   # shape only, no colours
    if err:
        return err
    src = _model_file(result)
    if not src:
        return "The 3D app answered without a model file."
    path = _new_name(_out_folder("3d"), description or os.path.basename(picture), os.path.splitext(src)[1])
    shutil.copyfile(src, path)
    try:
        os.startfile(path)                             # opens in Windows 3D Viewer if it is installed
    except OSError:
        pass
    return f"Saved the 3D model: {path} (open it with 3D Viewer, Blender or any .glb viewer)"


# ------------------------------------------------------------------ video generation
@tool("generate_video", "Make a NEW short video clip (2 to 5 seconds) from a description, optionally starting from one "
      "of HIS pictures or with up to 4 pictures of people/objects that must appear in it (free online apps: "
      "Lightricks LTX Video, LTX 2.5 multi-subject). Saves an MP4 in Videos\\Jarvis Creations and plays it. "
      "It takes about one to three minutes.",
      {"prompt": S("what happens in the video, in English, with details"),
       "start_picture": S("optional: a picture the video starts from (it comes to life)"),
       "subjects": {"type": "array", "items": {"type": "string"},
                    "description": "optional: up to 4 picture files of people or objects to put in the video"},
       "seconds": N("length, 2 to 5 (default 3)")}, required=["prompt"], risk=CONFIRM, group="hf_create",
      describe=lambda a: f"make a video: \"{a.get('prompt', '')[:80]}\" with a free online video AI"
                         + (" (your pictures are uploaded)" if a.get("start_picture") or a.get("subjects") else ""))
def generate_video(prompt, start_picture="", subjects=None, seconds=3):
    from gradio_client import handle_file
    sec = float(min(5, max(2, float(seconds or 3))))
    subs = [handle_file(_input_file(p, IMAGE_KINDS)) for p in (subjects or [])[:4]]
    start = handle_file(_input_file(start_picture, IMAGE_KINDS)) if start_picture else None
    if subs:                                           # the multi-subject app: people/objects from his pictures
        extra = dict(zip(["subject_1", "subject_2", "subject_3", "subject_4"], subs))
        result, err = _run(["saurhb353/LTX25-Multi-Subject-Reference"], lambda c, s: c.submit(
            api_name="/generate", prompt=prompt, scene_image=start, seconds=sec, **extra))
    else:
        mode = "image-to-video" if start else "text-to-video"
        result, err = _run(["Lightricks/ltx-video-distilled"], lambda c, s: c.submit(
            api_name="/image_to_video" if start else "/text_to_video", prompt=prompt, input_image_filepath=start,
            mode=mode, duration_ui=sec, height_ui=512, width_ui=704, randomize_seed=True))
    if err:
        return err
    src = _file_of(result)
    if not src:
        return "The video app answered without a video."
    path = _new_name(_out_folder("video"), prompt, os.path.splitext(src)[1] or ".mp4")
    shutil.copyfile(src, path)
    os.startfile(path)
    return f"Saved and started playing the video: {path}"
