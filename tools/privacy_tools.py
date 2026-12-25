"""Microphone privacy and the personal wake word, by voice or chat."""
from core import config, events, privacy, voiceprint
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
B = lambda d: {"type": "boolean", "description": d}


@tool("microphone", "Turn his microphone OFF (Jarvis stops hearing anything), back ON (only possible by typing or "
      "from the phone: he cannot be heard while it is off), or say whether it is on.",
      {"action": S("off, on or status")}, required=["action"])
def microphone(action="status"):
    a = str(action).lower()
    if a == "off":
        privacy.set_mic(False, "voice/chat")
        return ("Microphone OFF: I hear nothing now. Turn it on with the Mic button, the tray icon, the phone page"
                + (f" or the {config.get('audio.mic_hotkey')} key" if config.get("audio.mic_hotkey") else "") + ".")
    if a == "on":
        privacy.set_mic(True, "chat")
        return "Microphone ON."
    return "The microphone is " + ("ON" if privacy.mic_on() else "OFF") + "."


@tool("privacy_settings", "Microphone privacy settings: mute while the PC is locked, keep his words out of the log "
      "files, a key that turns the microphone on/off, and 'wake word only in my voice'.",
      {"mute_when_locked": B("microphone off while the PC is locked"), "log_speech": B("write what he says into logs"),
       "mic_hotkey": S("key that toggles the microphone (pause, f9, scrolllock...; 'none' = no key)"),
       "personal_wake_word": B("true = ignore other people's Hey Jarvis, only his own voice (needs training first); false = everybody")})
def privacy_settings(mute_when_locked=None, log_speech=None, mic_hotkey=None, personal_wake_word=None):
    vals = {}
    if mute_when_locked is not None:
        vals["privacy.mute_when_locked"] = bool(mute_when_locked)
    if log_speech is not None:
        vals["privacy.log_speech"] = bool(log_speech)
    if mic_hotkey is not None:
        from core import voice
        k = str(mic_hotkey).strip().lower()
        k = "" if k in ("none", "off", "no", "") else k
        if k and k not in voice.VK:
            raise ToolError(f"'{mic_hotkey}' is not a key I can watch. Try pause, scrolllock or f1-f24.")
        if k and k == str(config.get("audio.push_to_talk_key", "")).lower():
            raise ToolError("That key is already the push-to-talk key.")
        vals["audio.mic_hotkey"] = k
    if personal_wake_word is not None:
        if personal_wake_word and not voiceprint.trusted():
            raise ToolError("The personal wake word is not trained yet: say 'train my wake word' (it opens the "
                            "recording window) first.")
        vals["audio.personal_wake_word"] = bool(personal_wake_word)
    if not vals:
        st = voiceprint.status()
        return (f"Microphone {'ON' if privacy.mic_on() else 'OFF'}; off while locked: "
                f"{config.get('privacy.mute_when_locked', False)}; words in logs: {config.get('privacy.log_speech', True)}; "
                f"mic key: {config.get('audio.mic_hotkey') or 'none'}; personal wake word: "
                f"{'only his voice' if st['on'] else 'trained and in use, other people are heard too' if st['trained'] else 'not trained'}.")
    config.save_values(vals)
    if "audio.personal_wake_word" in vals:
        from core import wakeword
        wakeword.unload()
    return "Saved: " + ", ".join(f"{k.split('.')[-1]} = {v if v != '' else 'none'}" for k, v in vals.items()) + "."


@tool("train_wake_word", "Open the window that teaches 'Hey Jarvis' his own voice (he records a few takes; offline).", {})
def train_wake_word():
    if not events.gui_active:
        raise ToolError("The training needs the Jarvis window (start Jarvis with the window).")
    events.emit("wake_trainer")
    return "The recording window is open on the PC: say each line after the beep."


@tool("delete_voice_recordings", "Delete all his 'Hey Jarvis' recordings and the personal wake word model.", {},
      risk=CONFIRM)
def delete_voice_recordings():
    p, n = voiceprint.clips()
    voiceprint.delete_all()
    return f"Deleted {len(p) + len(n)} voice recordings and the personal model. The normal wake word is back."
