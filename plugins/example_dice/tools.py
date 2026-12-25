"""Example plugin: shows how a plugin adds tools. Enable it in the GUI Plugins tab."""
import random
from core.tool_registry import tool


@tool("roll_dice", "Roll one or more dice.", {"count": {"type": "number", "description": "how many dice"},
      "sides": {"type": "number", "description": "sides per die, default 6"}}, required=["count"])
def roll_dice(count, sides=6):
    rolls = [random.randint(1, int(sides)) for _ in range(max(1, min(int(count), 20)))]
    return f"Rolled {rolls}, total {sum(rolls)}."


@tool("flip_coin", "Flip a coin.")
def flip_coin():
    return random.choice(["Heads.", "Tails."])
