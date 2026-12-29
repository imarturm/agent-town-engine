"""Somebody's own agent in a run: the name, the instructions and the memory that it has elsewhere, given with the settings of its model:
{"provider": ..., "model": ..., "count": 1, "settings": {"own": {"name": "Iris", "instructions": "...", "memory": "..."}}}.
The log keeps them like every setting. What they prove is which model answered with these words, not that the agent is the same elsewhere."""
import json, re

PARTS = dict(name=24, instructions=30_000, memory=30_000)      # and the most characters of each


def of(settings):
    """The three parts, from the settings of an agent as a dict or as the log keeps them."""
    try:
        x = json.loads(settings or "{}") if isinstance(settings, str) else settings
    except (ValueError, RecursionError):                    # a log of somebody else's making
        x = None
    x = x.get("own") if isinstance(x, dict) else None
    return {k: v for k, v in x.items() if k in PARTS and isinstance(v, str)} if isinstance(x, dict) else {}


def checked(x):
    """Only what was filled in, or a ValueError that says what is wrong."""
    if not isinstance(x, dict) or (odd := set(x) - set(PARTS)) or not all(isinstance(v, str) for v in x.values()):
        raise ValueError("own is an agent of your own: name, instructions and memory, each a text" + (f". There is no {', '.join(sorted(map(str, odd)))}" if isinstance(x, dict) and odd else ""))
    x = {k: v.strip() for k, v in x.items() if v.strip()}
    if long := [f"{k} has {len(v):,} characters, and {PARTS[k]:,} fit" for k, v in x.items() if len(v) > PARTS[k]]:
        raise ValueError("; ".join(long))
    if "name" in x and not (len(x["name"]) >= 2 and re.fullmatch(r"[^\W_]([\w \-]*[^\W_])?", x["name"]) and "_" not in x["name"]):
        raise ValueError("a name has 2 to 24 letters, digits, spaces and hyphens, and starts and ends with a letter or digit")
    if not x:
        raise ValueError("own needs a name, instructions or a memory")
    return x


def told(system, settings):
    """The instructions that everybody reads, and after them those of this agent alone."""
    from .view import q
    mine = of(settings).get("instructions")
    return system + (f"\n\nYOUR OWN INSTRUCTIONS\nOnly you see these. They come from the person who set you up.\n{q(mine)}" if mine else "")


def later(settings):
    """For an agent that takes the place of another: the same instructions, but it is somebody else, with nothing to remember."""
    x = {k: v for k, v in of(settings).items() if k == "instructions"}
    return {**{k: v for k, v in settings.items() if k != "own"}, **({"own": x} if x else {})}
