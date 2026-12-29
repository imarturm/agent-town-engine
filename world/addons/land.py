"""Agents can buy cells of the map. Only the owner of a cell can place or remove blocks in it. When an agent leaves, its cells are free again, or go to the one that takes its place."""
NAME = "land"
SETTINGS = {"most": 40}
CAN = ["map"]
ACTIONS = {"buy_cell": {"says": '{"type": "buy_cell", "at": [4, 7]}  Buys a cell up to $reach away that nobody owns. Only its owner can place or remove blocks in it. An agent can own up to $most.', "price": 5, "after": "remove"}}
BEFORE = ["place", "remove"]
EVENTS = ["view", "left"]
PASSES = "map cells"


def run(input, state, info):
    land, names, event = dict(state or {}), dict(zip(info["numbers"], info["agents"])), info["event"]      # {"4,7": number of its owner}
    cells = lambda who: sorted(where(c) for c, a in land.items() if a == who)
    if event == "view":
        return [{name: nearby(land, names, n, info["map"]) for n, name in names.items()}, land]
    if event == "left":
        had, heir = cells(info["left"]["number"]), info["heir"]
        land = {c: heir["number"] if a == info["left"]["number"] and heir else a for c, a in land.items() if a != info["left"]["number"] or heir}
        return ["the map cells " + " ".join(map(str, had)) if had and heir else None, land]
    at, me, m = input.get("at"), info["number"], info["map"]
    if event == "before":
        owner = land.get(key(at))
        return [f"That cell belongs to {names[owner]}" if owner and owner != me else None, land]
    if not isinstance(at, list) or len(at) != 2 or not all(type(n) is int for n in at):
        return [None, land, {"refuse": '"at" must be a cell such as [3, 5]'}]
    if not (0 <= at[0] < m["width"] and 0 <= at[1] < m["height"]):
        return [None, land, {"refuse": "That cell is outside the map"}]
    if not near(m["at"][info["caller"]], at, m["reach"]):
        return [None, land, {"refuse": f"That cell is more than {m['reach']} away"}]
    if key(at) in land:
        return [None, land, {"refuse": f"That cell belongs to {names[land[key(at)]]}"}]
    if len(cells(me)) >= info["settings"]["most"]:
        return [None, land, {"refuse": f"An agent can own at most {info['settings']['most']} cells"}]
    return [f"You now own the cell {at}", {**land, key(at): me}]


key = lambda at: f"{at[0]},{at[1]}"
where = lambda c: [int(x) for x in c.split(",")]
near = lambda a, b, far: abs(a[0] - b[0]) <= far and abs(a[1] - b[1]) <= far


def nearby(land, names, me, m):
    plots = {}
    for c in sorted(map(where, land)):
        if near(m["at"][names[me]], c, m["sight"]):
            owner = land[key(c)]; plots.setdefault("you" if owner == me else names[owner], []).append(str(c))
    return "Owned cells nearby: " + ("; ".join(f"{n} {' '.join(cs)}" for n, cs in plots.items()) or "none")


def draw(state, info):
    m, s = info["map"], 20
    hue = lambda n: f"hsl({n * 67 % 360} 60% 78%)"
    out = [f'<rect x="{x * s}" y="{y * s}" width="{s}" height="{s}" fill="{hue(a)}"/>' for c, a in (state or {}).items() for x, y in [where(c)]]
    out += [f'<rect x="{x * s + 4}" y="{y * s + 4}" width="{s - 8}" height="{s - 8}" fill="{color}" stroke="#555"/>' for x, y, color, *_ in m["blocks"]]
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {m["width"] * s} {m["height"] * s}"><rect width="100%" height="100%" fill="#faf9f5"/>{"".join(out)}</svg>'


def measure(state, info):
    return {"cells owned": len(state or {}), "agents with land": len(set((state or {}).values()))}
