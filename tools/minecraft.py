"""Jarvis plays Minecraft as a real player in your world (a mineflayer bot in minecraft\\bot.js).

How to play with him: start Minecraft (version 26.1 or older), open a world, press Esc > Open to LAN.
Then say "Jarvis, join my Minecraft world". He finds the LAN port in the game's log by himself.
In the game chat you can also type: jarvis follow me / jarvis mine iron 5 / jarvis guard me / jarvis stop."""
import os, re, subprocess, time
import requests
from core.config import ROOT
from core.tool_registry import tool, ToolError

BOT_DIR = os.path.join(ROOT, "minecraft")
BOT_URL = "http://127.0.0.1:8766"
MC_LOG = os.path.join(os.environ.get("APPDATA", ""), ".minecraft", "logs", "latest.log")
NEWEST_SUPPORTED = (26, 1)
_proc = None


def _log_text():
    try:
        with open(MC_LOG, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def lan_info():
    """(port, your player name, world version) from the game's log. Any of them can be None."""
    text = _log_text()
    ports = re.findall(r"(?:Published LAN server on port|The port number is \[?)\s*(\d{2,5})", text)
    user = re.findall(r"Setting user: (\S+)", text)
    ver = re.findall(r"Starting integrated minecraft server version (\S+)", text)
    return (int(ports[-1]) if ports else None, user[-1] if user else None, ver[-1] if ver else None)


def _version_tuple(v):
    nums = [int(x) for x in re.findall(r"\d+", v or "")[:3]]
    return tuple(nums) if nums else None


def _bot_running():
    try:
        return requests.get(BOT_URL + "/ping", timeout=1).ok
    except requests.ReadTimeout:                 # busy, not gone: a second bot must not be started
        return True
    except requests.RequestException:
        return False


def _start_bot():
    global _proc
    if _bot_running():
        return
    if not os.path.isdir(os.path.join(BOT_DIR, "node_modules")):
        raise ToolError("The Minecraft bot is not installed. Run 'npm install' in the jarvis\\minecraft folder.")
    log = open(os.path.join(ROOT, "logs", "minecraft-bot.log"), "a", encoding="utf-8")
    _proc = subprocess.Popen(["node", "bot.js"], cwd=BOT_DIR, stdout=log, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(50):
        if _bot_running():
            return
        if _proc.poll() is not None:
            raise ToolError("The Minecraft bot program stopped right away. See logs\\minecraft-bot.log.")
        time.sleep(0.2)
    raise ToolError("The Minecraft bot program did not start in 10 seconds.")


def send(action, timeout=40, **args):
    """Send one command to the bot. Returns its result (text or dict); raises ToolError on failure."""
    if action != "join" and not _bot_running():
        raise ToolError("I am not in Minecraft yet. Ask me to join your world first.")
    try:
        r = requests.post(BOT_URL + "/cmd", json={"action": action, **{k: v for k, v in args.items() if v is not None}},
                          timeout=timeout)
        data = r.json()
    except requests.RequestException as e:
        raise ToolError(f"The Minecraft bot did not answer: {e}")
    if not data.get("ok"):
        raise ToolError(data.get("error", "it failed"))
    return data.get("result")


def _announcer():
    """While the bot runs: say finished jobs, deaths and low health out loud."""
    import threading
    from core import events

    def loop():
        seen = time.time()
        while _bot_running():
            try:
                st = requests.post(BOT_URL + "/cmd", json={"action": "status"}, timeout=5).json().get("result", {})
                for e in st.get("events_full", []):
                    if e["t"] / 1000 > seen:
                        seen = e["t"] / 1000
                        text = e["text"]
                        if text.startswith("DONE "):
                            events.notify("minecraft", "Minecraft: " + text.split(": ", 1)[-1], "Minecraft")
                        elif text in ("I died",) or text.startswith("low health"):
                            events.notify("minecraft", "Minecraft: " + text, "Minecraft")
            except (requests.RequestException, ValueError, KeyError, TypeError):
                pass
            time.sleep(2)
    threading.Thread(target=loop, daemon=True, name="minecraft-announcer").start()


def _you():
    return lan_info()[1]


# ---------------------------------------------------------------- tools
@tool("minecraft_join",
      "Join the user's Minecraft world as a real player named Jarvis (to play together: follow, mine, fight, guard). "
      "The world must be open to LAN; the port is found automatically from the game log.",
      {"port": {"type": "integer", "description": "LAN port, only if the user says it"},
       "host": {"type": "string", "description": "only for another computer or a server address; default this PC"}},
      required=[])
def minecraft_join(port=None, host=None):
    found_port, user, ver = lan_info()
    port = port or found_port
    if not port:
        raise ToolError("I cannot find an open LAN world. In Minecraft press Esc, then 'Open to LAN', "
                        "then 'Start LAN World', and ask me again.")
    vt = _version_tuple(ver)
    if vt and vt > NEWEST_SUPPORTED and not host:
        raise ToolError(f"Your world runs Minecraft {ver}, which is too new for my bot (newest I can join: "
                        f"{'.'.join(map(str, NEWEST_SUPPORTED))}). In his launcher (Dawn) pick version 26.1, open the world, "
                        "open it to LAN and ask me again.")
    _start_bot()
    result = send("join", timeout=40, host=host or "127.0.0.1", port=int(port), username="Jarvis")
    _announcer()
    return f"{result} You are {user or 'the other player'}. Say things like 'follow me', 'mine some iron', 'guard me'."


@tool("minecraft_leave", "Leave the Minecraft world (Jarvis's player disconnects).", required=[])
def minecraft_leave():
    try:
        return send("leave", timeout=10)
    finally:
        if _proc and _proc.poll() is None:
            _proc.terminate()


@tool("minecraft_status",
      "What Jarvis's Minecraft player sees and has: health, food, position, inventory, nearby mobs and players, "
      "what he is doing, and recent events (chat, deaths, finished jobs). Use it before deciding what to do.",
      {"detailed": {"type": "boolean", "description": "also list the blocks around him"}}, required=[])
def minecraft_status(detailed=False):
    return send("look" if detailed else "status", timeout=15)


@tool("minecraft_do",
      "Make Jarvis's Minecraft player act. Actions: follow (follow the user), come (walk to the user), stop, "
      "guard (follow the user and fight monsters near them), collect (mine or chop a block: wood, stone, iron, "
      "coal, diamond, sand... with count), attack (nearest hostile mob, or a named mob), give (toss an item to the "
      "user), craft (item id like 'crafting_table', 'wooden_pickaxe', 'stick'), equip (an item, or 'best' for best "
      "weapon and armor), eat, sleep (nearest bed), goto (x, y, z coordinates), say (write in the game chat). "
      "Long actions (collect, goto, craft...) keep going in the game and Jarvis announces when they finish: don't "
      "wait or poll, just tell the user it's under way. Play smart: e.g. for a pickaxe "
      "collect wood, craft planks, sticks, a crafting table, then the pickaxe.",
      {"action": {"type": "string", "enum": ["follow", "come", "stop", "guard", "collect", "attack", "give", "craft",
                                             "equip", "eat", "sleep", "goto", "say"]},
       "block": {"type": "string", "description": "collect: what to mine/chop, e.g. 'wood', 'iron', 'oak_log'"},
       "item": {"type": "string", "description": "give/craft/equip: item id, e.g. 'oak_planks', 'iron_ingot'"},
       "count": {"type": "integer", "description": "collect/give/craft: how many"},
       "mob": {"type": "string", "description": "attack: e.g. 'zombie', 'creeper'; leave out for the nearest monster"},
       "x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"},
       "text": {"type": "string", "description": "say: the chat message"}},
      required=["action"])
def minecraft_do(action, block=None, item=None, count=None, mob=None, x=None, y=None, z=None, text=None):
    you = _you()
    player = you if action in ("follow", "come", "guard", "give") else None
    if action == "goto" and (x is None or z is None):
        raise ToolError("goto needs x and z coordinates.")
    if action == "collect" and not block:
        raise ToolError("collect needs a block, e.g. 'wood' or 'iron'.")
    if action in ("give", "craft") and not item:
        raise ToolError(f"{action} needs an item.")
    if action == "say" and not text:
        raise ToolError("say needs text.")
    try:
        return send(action, block=block, item=item, count=count, mob=mob, x=x, y=y, z=z, text=text, player=player)
    except ToolError as e:
        if player and "cannot see" in str(e):         # the log name may differ: fall back to the nearest player
            return send(action, block=block, item=item, count=count, mob=mob, x=x, y=y, z=z, text=text)
        raise
