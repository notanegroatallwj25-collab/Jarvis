"""Voice and personality settings by voice: speed, volume, voices, how he listens, personality, answer length,
which background notices he says aloud."""
import re
from core import config, events
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
B = {"type": "boolean"}


@tool("voice_settings",
      "Change how Jarvis speaks and listens. speed like '+10%' / '-15%' (or 'faster' / 'slower'); volume 0-150 "
      "(or 'louder' / 'quieter'); voice_en / voice_ar: Microsoft neural voice names (e.g. en-GB-RyanNeural, "
      "ar-JO-SanaNeural); listen: always, wake_word (only after 'Hey Jarvis') or push_to_talk; push_to_talk_key "
      "(F8, mouse4...); personality: classic, formal, friendly, calm; length: short, normal, detailed; speak_<kind> "
      "turns spoken notices on/off for reminders, prayer, briefing, jobs, minecraft, system; quiet_hours like "
      "'23:00-07:00' ('off' to clear). Call with nothing to hear the current settings.",
      {"speed": S("e.g. +10%, -15%, faster, slower, normal"), "volume": S("0-150, louder, quieter"),
       "voice_en": S("English neural voice name"), "voice_ar": S("Arabic neural voice name"),
       "listen": {"type": "string", "enum": ["always", "wake_word", "push_to_talk"]},
       "push_to_talk_key": S("F1-F24, mouse4, mouse5, capslock, scrolllock, pause, rightctrl"),
       "personality": {"type": "string", "enum": ["classic", "formal", "friendly", "calm"]},
       "length": {"type": "string", "enum": ["short", "normal", "detailed"]},
       "speak_reminders": B, "speak_prayer": B, "speak_briefing": B, "speak_jobs": B, "speak_minecraft": B,
       "speak_system": B, "quiet_hours": S("HH:MM-HH:MM or off")}, required=[])
def voice_settings(**a):
    v = {}
    if a.get("speed"):
        cur = int(re.sub(r"[^\d-]", "", str(config.get("audio.tts_rate", "+0%"))) or 0)
        sp = str(a["speed"]).lower().strip()
        n = {"faster": cur + 15, "slower": cur - 15, "normal": 0}.get(sp)
        if n is None:
            m = re.fullmatch(r"([+-]?\d{1,3})\s*%?", sp)
            if not m:
                raise ToolError("speed must look like +10% or -15%, or be faster / slower / normal")
            n = int(m.group(1))
        n = max(-50, min(100, n))
        v["audio.tts_rate"] = f"{n:+d}%"
    if a.get("volume") is not None and str(a.get("volume")) != "":
        cur = float(config.get("audio.tts_volume", 100))
        vol = str(a["volume"]).lower().strip().rstrip("%")
        n = {"louder": cur + 20, "quieter": cur - 20, "normal": 100}.get(vol)
        if n is None:
            try:
                n = float(vol)
            except ValueError:
                raise ToolError("volume must be a number 0-150, or louder / quieter / normal")
        v["audio.tts_volume"] = int(max(0, min(150, n)))
    for key, cfg in (("voice_en", "audio.tts_voice_en"), ("voice_ar", "audio.tts_voice_ar")):
        if a.get(key):
            name = str(a[key]).strip()
            if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}-\w+Neural", name):
                raise ToolError(f"'{name}' is not a neural voice name (like en-GB-RyanNeural).")
            v[cfg] = name
    if a.get("listen"):
        v["audio.listen_mode"] = a["listen"]
    if a.get("push_to_talk_key"):
        from core import voice
        key = str(a["push_to_talk_key"]).lower().replace(" ", "")
        if key not in voice.VK:
            raise ToolError("Unknown key. Use F1-F24, mouse4, mouse5, capslock, scrolllock, pause, rightctrl, a letter.")
        v["audio.push_to_talk_key"] = key
    if a.get("personality"):
        v["style.personality"] = a["personality"]
    if a.get("length"):
        v["style.reply_length"] = a["length"]
    for kind in events.KINDS:
        if a.get(f"speak_{kind}") is not None:
            v[f"notifications.speak_{kind}"] = bool(a[f"speak_{kind}"])
    if a.get("quiet_hours"):
        q = str(a["quiet_hours"]).strip().lower()
        if q in ("off", "none", "no"):
            q = ""
        elif not re.fullmatch(r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}", q):
            raise ToolError("quiet_hours must look like 23:00-07:00, or off")
        v["notifications.quiet_hours"] = q
    only_mood = [k for k in v if k in config.OVERLAY]
    if v:
        config.save_values(v)
        if "audio.listen_mode" in v:
            from core import voice
            voice.start_listen_mode()
    spoken = [k for k in events.KINDS if config.get(f"notifications.speak_{k}", True)]
    state = (f"Speed {config.get('audio.tts_rate')}, volume {config.get('audio.tts_volume', 100)}%, voices "
             f"{config.get('audio.tts_voice_en')} / {config.get('audio.tts_voice_ar')}, listening: "
             f"{config.get('audio.listen_mode', 'always')}"
             + (f" (key {config.get('audio.push_to_talk_key')})" if config.get('audio.listen_mode') == "push_to_talk" else "")
             + f", personality {config.get('style.personality', 'classic')}, answers {config.get('style.reply_length', 'normal')}"
             + f", spoken notices: {', '.join(spoken) or 'none'}"
             + (f", quiet hours {config.get('notifications.quiet_hours')}" if config.get('notifications.quiet_hours') else ""))
    if only_mood:
        from core import moods
        return f"Saved for {moods.active().name} mood only (his normal settings did not change). " + state + "."
    return ("Saved. " if v else "") + state + "."
