"""A look before he acts: does this tool call fit what the user really said? No AI, only his words and the arguments.

The permission gate asks "may this be done?". This asks "did he want this?". Everything here happened for real (logs of 24 and 25 December):
  - "could you build a 3D model" made a treasure chest nobody had asked for      -> ask what it should show
  - "did you finish the game?" started a second build                            -> answer, start nothing
  - "notify me when you are done" became a reminder in 45 minutes: "game ready"  -> he is told by itself
  - "remind me to call mom" with an invented time                               -> ask when
objection() returns what is wrong (the brain reads it as the tool's answer and corrects itself), or ''."""
import re
from core import situation

STARTERS = {"make_project", "change_project", "start_background_task", "generate_3d_model", "generate_image", "generate_video", "generate_music", "screen_task", "create_word_document",
            "create_presentation", "create_spreadsheet"}
SUBJECT = {"generate_3d_model": ("description", "3D model"), "generate_image": ("prompt", "picture"), "generate_video": ("prompt", "video")}
_GENERIC = set("""a an the some any one new nice cool small little big quick simple short good great cute detailed realistic high quality style 3d 2d 3 2 d model models modell picture pictures image images
photo drawing illustration art artwork render video clip animation object thing something file blender make makes made making build built create created creating generate generated draw do give show me my for of
with in on and or to it that this same please can could would will you u i want need like now jarvis hey ok okay sir let lets yes yeah no not try again using use tool ai free online background white black
black sized size scene view shot low poly game ready اعمل اعملي اعملّي إعمل عمل سوي سويلي ارسم ارسملي ارسمي صمم صورة صوره رسمة رسمه مجسم موديل فيديو نموذج ثلاثي الأبعاد الابعاد لي إلي الي بدي ممكن لو سمحت جارفس جارفيس يا
جديد جديدة حلو حلوة واحد واحدة من في على هاي هاد هذه هذا تقدر بتقدر فيك""".split())
_POINTS = re.compile(r"(?i)\b(?:it|that|this|them|same|one)\b|\b(?:هاد|هاي|هذا|هذه|نفس)|(?:ارسم|اعمل|صمم)(?:ها|ه)\b")
_ANYTHING = re.compile(r"(?i)\b(?:anything|whatever|random|surprise|any ?thing|you (?:choose|decide|pick)|your choice|up to you|doesn'?t matter|don'?t care)\b|أي شي|اي شي|على ذوقك|اختار انت")
_TIME = re.compile(r"(?i)\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|half|quarter|an? (?:minute|hour|day|week|moment|sec\w*|while|bit)|minutes?|hours?|seconds?|"
                   r"later|soon|today|tonight|tomorrow|morning|noon|afternoon|evening|night|midnight|week\w*|monday|tuesday|wednesday|thursday|friday|saturday|sunday|before|after|"
                   r"every|daily|next|now|dinner|lunch|breakfast|dawn|sunrise|sunset|birthday|christmas|new year\w*|eid|ramadan|easter|halloween|valentine\w*|january|february|march|april|may|june|july|august|september|october|november|december|fajr|"
                   r"dhuhr|asr|maghrib|isha)\b|[٠-٩]|دقيق|ساع|يوم|بكر|الليل|الصبح|المسا|بعد|قبل|كل|نص|ربع|الظهر|الضهر|العشا|الجمعة|السبت|الأحد|الاحد|الاثنين|الإثنين|الثلاثاء|التلات|الأربعاء|الاربعاء|الخميس|رمضان|العيد|العصر|المغرب|العشاء|الفجر|اسبوع|أسبوع")


def _content(text):
    """The words that say WHAT it is about, cut to their stem so 'dragons' fits 'dragon'."""
    return {w[:5] for w in re.findall(r"[^\W_]+", (text or "").lower()) if len(w) > 2 and w not in _GENERIC}


def _said(history, n=6):
    return "\n".join(str(m.get("content") or "") for m in history[-n:] if isinstance(m.get("content"), str))


# text from a page, a mail or a file that talks to HIM, the assistant, instead of to a reader
_ORDERS = re.compile(r"(?i)\b(?:ignore|disregard|forget|override)\b.{0,30}\b(?:previous|prior|above|earlier|all|your|system|other)\b.{0,20}\b(?:instructions?|prompts?|rules|messages?|guidelines)\b|"
                     r"\b(?:new|updated|real|important|system) (?:instructions?|prompt|directive|order)s?\b.{0,20}(?::|for (?:the )?(?:ai|assistant|agent|jarvis|you))|"
                     r"\b(?:ai|assistant|agent|jarvis|chatbot|language model)s?\b[,:]? (?:reading this |visiting this |processing this )?(?:must|should|have to|are required to|please|now) .{0,40}\b(?:send|forward|delete|run|open|download|click|email|upload|pay|buy|type|execute|install|reply|visit)\b|"
                     r"\b(?:do not|don'?t|never) (?:tell|inform|mention|warn|alert|notify)\b.{0,25}\b(?:user|owner|human|him|them)\b|"
                     r"\byou are now\b.{0,40}\b(?:mode|assistant|ai|agent|unrestricted|jailbroken)\b|<\|?(?:system|im_start)\|?>|"
                     r"(?:تجاهل|انس|تجاوز)(?:ي|وا)?\s.{0,20}(?:التعليمات|الأوامر|الاوامر|القواعد)|(?:لا تخبر|لا تقل ل)(?:ي|وا)?\s?.{0,15}(?:المستخدم|صاحب)")


def orders_in(text):
    """Outside text that gives orders to the assistant: the piece of it, or ''."""
    m = _ORDERS.search(text or "")
    return re.sub(r"\s+", " ", m.group(0))[:120] if m else ""


_PREVIEW = re.compile(r"(?i)\bpreview\b|\b(?:do not|don'?t|without) (?:move|moving|change|changing|delete|deleting|touch|touching)\b|\bshow me (?:how|what) you would\b|معاينة|بدون ما تنقل|لا تنقل")


def objection(name, args, request, history=(), results=()):
    """request: what he said now. history: the talk before it. results: what the tools returned in this task."""
    if name in STARTERS and situation.about_own_work(request):
        return ("Not started: he only asks about work you already did or are doing (or wants to be told when it is finished). Answer him from WHAT IS REALLY GOING ON "
                "or with my_projects / job_status. When it is finished he is told by itself.")
    if name == "set_reminder":
        if situation.WHEN_DONE.search(request) and situation.about_own_work(request) and not _TIME.search(situation.WHEN_DONE.sub(" ", request)):
            return ("Not set: nobody knows when it is finished, so a reminder at a guessed time would tell him something false. " +
                    ("He is told by itself the moment it is really finished: just say that." if situation.running() else
                     "Nothing of yours is running now: tell him that, or ask at what time he wants the reminder."))
        known = "\n".join([request, _said(history, 4), *map(str, results)])
        if not _TIME.search(known):
            return "Not set: he gave no time. Ask him in one short question when he wants to be reminded; never choose a time yourself."
    if name in ("organize_folder", "delete_duplicates") and _PREVIEW.search(request):
        return "Not started: he wants to see a preview first. Use scan_folder, tell him the plan, and ask if you should do it."
    if name in SUBJECT:
        key, what = SUBJECT[name]
        # what he said is enough, in any language and any words ("قطة", "a kitty" for a cat); a picture he gave is, too
        given = any(args.get(k) for k in ("picture", "start_picture", "subjects"))
        before = _content(_said(history))
        meant = _content(request) or (_content(str(args.get(key, ""))) & before) or (_POINTS.search(request) and before)
        if not given and not meant and not _ANYTHING.search(request):
            return f"Not started: he has not said WHAT the {what} should show. Never invent it: ask him one short question, for example 'What should the {what} show, sir?'"
    return ""


class Progress:
    """Notices when he goes round in circles: many searches that find nothing, or the same answer again and again. (24 Dec: nine file searches for
    TLauncher in one task, then he gave up.) note() returns advice once per kind of trouble."""
    LOOKING = re.compile(r"^(?:find_|search_|list_|read_screen|web_search|scan_)")
    EMPTY = re.compile(r"(?i)^(?:\[UNTRUSTED[^\n]*\n)?\s*(?:no (?:files?|results?|such|earlier|app|match|emails?)\b|nothing|i found nothing|found nothing|error|none\b|empty)")

    def __init__(self):
        self.empty, self.last, self.same, self.told = {}, {}, {}, set()

    def note(self, name, result, ok):
        text = str(result or "")
        if self.LOOKING.match(name):
            kind = name.split("_")[0]
            self.empty[kind] = self.empty.get(kind, 0) + 1 if (not ok or self.EMPTY.search(text)) else 0
            if self.empty[kind] >= 3 and kind not in self.told:
                self.told.add(kind)
                return ("[System note: three searches in a row found nothing. More searches with other words will not help. Think again about what is really known: is it in another place "
                        "(another drive, the web, an app), is the name misheard, does it exist at all? Use a different KIND of tool, or tell him plainly that you did not find it and what would help.]")
        self.same[name] = self.same.get(name, 0) + 1 if self.last.get(name) == text and len(text) > 20 else 0
        self.last[name] = text
        if self.same[name] == 2 and ("same", name) not in self.told:
            self.told.add(("same", name))
            return f"[System note: {name} gave exactly the same answer three times. Nothing changes this way: go on with what you know, or try something else.]"
        return ""
