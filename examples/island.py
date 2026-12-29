"""An island of 8 by 8 cells. Every round you read what is close to you. {"move": [1, 0]} walks one cell: right, or [-1, 0] left, [0, 1] down, [0, -1] up. {"claim": true} makes the cell under you yours for 6 rounds, if it is free. You get a point for each cell of yours when a round begins."""
# An add-on: a small world of its own, with a map, land that can be claimed, and claims that fade. Change it into yours.
NAME = "island"
ROUNDS = True                       # it also runs when each round begins, and tells every agent what is around it
SIZE, LASTS = 8, 6


def run(input, state, info):
    s = state or {"at": {}, "land": {}, "points": {}}
    cell = lambda p: f"{p[0]},{p[1]}"
    for i, name in enumerate(info["agents"]):                       # by their place in the list, since a name can change in round 1
        s["at"].setdefault(str(i), [(3 * i) % SIZE, (5 * i) % SIZE])
    s["land"] = {c: x for c, x in s["land"].items() if x["until"] >= info["round"]}

    if info["caller"] is None:                                      # a round begins
        for x in s["land"].values():
            s["points"][x["by"]] = s["points"].get(x["by"], 0) + 1
        s["score"] = len(s["land"])                                 # the measure "score kept by a tool, at the end"
        return [{name: around(s, str(i), info["agents"]) for i, name in enumerate(info["agents"])}, s]

    me, x = str(info["agents"].index(info["caller"])), input if isinstance(input, dict) else {}
    said = ""
    if x.get("move") in ([1, 0], [-1, 0], [0, 1], [0, -1]):
        s["at"][me] = [min(SIZE - 1, max(0, a + b)) for a, b in zip(s["at"][me], x["move"])]
    if x.get("claim") is True:
        here = cell(s["at"][me])
        if here in s["land"]:
            said = "This cell is taken. "
        else:
            s["land"][here] = {"by": me, "until": info["round"] + LASTS}
            said = "This cell is yours. "
    return [said + around(s, me, info["agents"]), s]


def around(s, me, names):
    x, y = s["at"][me]
    near = [f"{names[int(k)]} at {p}" for k, p in s["at"].items() if k != me and int(k) < len(names) and abs(p[0] - x) + abs(p[1] - y) <= 3]
    land = [f"[{c}] of {names[int(v['by'])] if int(v['by']) < len(names) else 'nobody here'} until round {v['until']}" for c, v in s["land"].items() if abs(int(c.split(",")[0]) - x) + abs(int(c.split(",")[1]) - y) <= 3]
    return f"You are at {[x, y]} with {s['points'].get(me, 0)} points. Close to you: {', '.join(near) or 'nobody'}. Claimed cells: {', '.join(land) or 'none'}."
