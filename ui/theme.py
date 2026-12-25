"""Look of the window: the MY LIFE OS identity (near-black zinc, violet-to-teal gradient, IBM Plex Sans Arabic)
in dark or light, or the original Jarvis cyan. Settings: ui.style (mylifeos / classic), ui.theme (dark / light),
ui.language (en / ar). A change applies the next time the window opens.

c(hex) adapts any other colour written in the window code to the light theme (dark backgrounds become light,
light text becomes dark, bright accent colours stay)."""
import colorsys, os
from core import config

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")

STYLE = str(config.get("ui.style", "mylifeos")).lower()
MODE = "light" if str(config.get("ui.theme", "dark")).lower() == "light" else "dark"
LANG = "ar" if str(config.get("ui.language", "en")).lower().startswith("ar") else "en"

PALETTES = {
    ("mylifeos", "dark"): dict(BG="#09090b", PANEL="#0f0f12", PANEL2="#18181b", LINE="#27272a", CARD="#111114",
                               ACCENT="#2dd4bf", ACCENT2="#14b8a6", TEXT="#fafafa", DIM="#a1a1aa", VIOLET="#8b7cf6",
                               USER_BUBBLE="#5b4fd6", GOOD="#34d399", WARN="#fbbf24", BAD="#f87171"),
    ("mylifeos", "light"): dict(BG="#f6f6f8", PANEL="#ffffff", PANEL2="#efeff3", LINE="#e1e1e6", CARD="#ffffff",
                                ACCENT="#0d9488", ACCENT2="#14b8a6", TEXT="#18181b", DIM="#5b5b66", VIOLET="#6d5df0",
                                USER_BUBBLE="#7c6cf0", GOOD="#15803d", WARN="#b45309", BAD="#dc2626"),
    ("classic", "dark"): dict(BG="#0a0d14", PANEL="#10141d", PANEL2="#171d2a", LINE="#242d3d", CARD="#131925",
                              ACCENT="#22d3ee", ACCENT2="#0891b2", TEXT="#e8edf5", DIM="#8892a6", VIOLET="#8b5cf6",
                              USER_BUBBLE="#3b3f9e", GOOD="#34d399", WARN="#fbbf24", BAD="#f87171"),
    ("classic", "light"): dict(BG="#f4f7fb", PANEL="#ffffff", PANEL2="#eaf0f7", LINE="#d8e0ea", CARD="#ffffff",
                               ACCENT="#0891b2", ACCENT2="#06b6d4", TEXT="#0f172a", DIM="#526079", VIOLET="#7c3aed",
                               USER_BUBBLE="#4f46e5", GOOD="#15803d", WARN="#b45309", BAD="#dc2626"),
}
P = PALETTES.get((STYLE if STYLE in ("mylifeos", "classic") else "mylifeos", MODE))
GRADIENT = ("#8b7cf6", "#2dd4bf")              # the MY LIFE OS logo gradient


def c(hex_color):
    """A colour from the window code, adapted to the light theme."""
    if MODE == "dark" or not isinstance(hex_color, str) or not hex_color.startswith("#") or len(hex_color) != 7:
        return hex_color
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    if s < 0.35 or l < 0.22 or l > 0.8:       # greys, dark surfaces, light text: flip the lightness
        l = 1 - l
        l = 0.93 + (l - 0.78) * 0.3 if l > 0.78 else min(l, 0.45)
        s *= 0.6
    else:                                     # bright accents: a little darker for contrast on white
        l = min(l, 0.45)
    r, g, b = colorsys.hls_to_rgb(h, max(0, min(1, l)), max(0, min(1, s)))
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


# ---------------------------------------------------------------- fonts
FONT = TITLE_FONT = "Segoe UI"
_loaded = False


def load_fonts():
    """IBM Plex Sans Arabic (free, OFL; Arabic + Latin), loaded for this program only: nothing is installed."""
    global FONT, TITLE_FONT, _loaded
    if _loaded:
        return FONT
    _loaded = True
    if STYLE != "mylifeos":
        FONT, TITLE_FONT = "Segoe UI", "Segoe UI Semibold"
        return FONT
    try:
        import ctypes
        folder = os.path.join(ASSETS, "fonts")
        n = 0
        for f in os.listdir(folder):
            if f.lower().endswith(".ttf"):
                n += ctypes.windll.gdi32.AddFontResourceExW(os.path.join(folder, f), 0x10, 0)   # FR_PRIVATE
        if n:
            FONT, TITLE_FONT = "IBM Plex Sans Arabic", "IBM Plex Sans Arabic SemiBold"
    except Exception:
        FONT, TITLE_FONT = "Segoe UI", "Segoe UI Semibold"
    return FONT


def title_font_name():
    """Tk names the SemiBold face as its own family on Windows; fall back to the regular one in bold if not."""
    try:
        import tkinter.font as tkf
        fams = set(tkf.families())
        if TITLE_FONT in fams:
            return TITLE_FONT
        if FONT in fams:
            return FONT
    except Exception:
        pass
    return "Segoe UI Semibold"


def logo(size=28):
    """The MY LIFE OS logo as a CTkImage (or None)."""
    try:
        import customtkinter as ctk
        from PIL import Image
        img = Image.open(os.path.join(ASSETS, "icon-512.png"))
        return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
    except Exception:
        return None


# ---------------------------------------------------------------- words in the window
AR = {"Chat": "المحادثة", "Plan & Jobs": "الخطة والمهام", "Activity": "النشاط", "Memory": "الذاكرة", "Files": "الملفات",
      "System": "النظام", "Prayer": "الصلاة", "Football": "كرة القدم", "Life": "حياتي", "Monitor": "المراقبة", "Tools & Plugins": "الأدوات",
      "Brains": "العقول", "Settings": "الإعدادات", "STOP": "إيقاف", "Hide": "إخفاء", "Quit": "خروج",
      "Background on": "الخلفية تعمل", "Background paused": "الخلفية متوقفة", "Starting...": "جارٍ التشغيل...",
      "Mark prayed": "صلّيت", "Refresh": "تحديث", "Live": "مباشر", "Today": "اليوم", "Tomorrow": "غداً",
      "Watch (official)": "شاهد (رسمي)", "Watch": "شاهد", "Save": "حفظ", "Add": "إضافة", "Done today": "تم اليوم"}


def t(text):
    """The window's words in his chosen language (ui.language)."""
    return AR.get(text, text) if LANG == "ar" else text
