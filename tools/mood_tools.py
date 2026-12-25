"""Moods and games by voice, for every wording the direct commands in core/moods.py do not catch."""
from core import games, moods
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
_LAST = [""]


def _quick(a, r, lang):
    return _LAST[0] or None


@tool("set_mood", "Switch Jarvis's MOOD, which really prepares this PC: night (whispering voice, dim screen, quiet), gaming "
      "(asks which game and starts it), coding (Claude, ChatGPT and VS Code), chess (Spotify Liked Songs and chess.com), "
      "studying (clears the desk, Liked Songs), eating (YouTube), normal (back to normal). Only when he asks for a mood or to "
      "prepare the PC for that activity, never because of what he feels. The result says what really happened: tell him exactly that.",
      {"mood": {"type": "string", "enum": list(moods.MOODS)}, "game": S("gaming only: the game, if he already named it")},
      required=["mood"], quick=_quick)
def set_mood(mood, game=""):
    from core import brain
    _LAST[0] = ""
    text, ok = moods.switch(mood, lang=brain.current_lang, game=game or "")
    _LAST[0] = text
    return text if ok else "Partly done. " + text


@tool("launch_game", "Start an installed game by name (Steam, Riot, Epic, Xbox, Minecraft, game folders) and check that it "
      "really runs. Use this for games, not open_app. If it is not installed it says so: never start another one instead.",
      {"name": S("the game he named")})
def launch_game(name):
    hits = games.find(name)
    if not hits:
        have = ", ".join(g.name for g in games.installed()) or "none"
        raise ToolError(f"{name} is not installed on this PC. Installed games: {have}. Tell him; do not start another game.")
    if len(hits) > 1:
        raise ToolError("Several games fit: " + ", ".join(g.name for g in hits) + ". Ask him which one.")
    from core import voice
    r = games.launch(hits[0], voice.check_stop)
    if not r.ok:
        raise ToolError(r.text)
    return r.text + (" (with the Dawn launcher)." if hits[0].source == "Dawn launcher" else ".")


@tool("installed_games", "List the games that are really installed on this PC.")
def installed_games():
    return ", ".join(f"{g.name} ({g.source})" for g in games.installed(refresh=True)) or "No games found on this PC."
