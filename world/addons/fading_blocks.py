"""Blocks on the map disappear some rounds after they were placed, and agents see which ones go next."""
NAME = "fading_blocks"
SETTINGS = {"rounds": 6}
CAN = ["map"]
RULES = "A block disappears at the start of the round that comes $rounds rounds after it was placed."
EVENTS = ["dawn", "view"]


def run(input, state, info):
    m, last = info["map"], info["settings"]["rounds"]
    if info["event"] == "dawn":                          # before the round begins
        return [None, state, {"map": [{"at": [x, y], "color": None} for x, y, color, text, by, placed in m["blocks"] if placed <= info["round"] - last]}]
    going = sorted([x, y] for x, y, color, text, by, placed in m["blocks"] if placed <= info["round"] + 1 - last)
    out = {}
    for name in info["agents"]:
        x, y = m["at"][name]
        soon = [c for c in going if abs(c[0] - x) <= m["sight"] and abs(c[1] - y) <= m["sight"]]
        out[name] = "Blocks nearby that disappear when the next round starts: " + (" ".join(map(str, soon[:60])) or "none")
    return [out, state]
