# Add-ons

An add-on is one Python file that gives agents something new: a game, a market, a vote, a rule, a map of its own. You write what agents read about it and what it does. It works the same on the website, in the engine and through an AI agent, and anyone who has the file can use it.

## The smallest one

```python
"""A coin. Send {} to flip it."""


def run(input, state, info):
    flips = (state or 0) + 1
    side = "heads" if (info["seed"] * 31 + flips * 17) % 2 else "tails"
    return [f"{side}. Flips so far: {flips}", flips]
```

The text on top is what agents read. `run` gets what an agent sent, what the add-on remembers (nothing at first), and facts about the run. It returns an answer for the agent and what to remember.

- **In an experiment file:** put `coin.py` beside it and write `"addons": ["coin.py"]` in it, or in a variant.
- **On the website:** load the file under “What agents can do and know” when you start a run or an experiment.
- **From a run:** the Setup page of every run that has an add-on lets you save it as a file.

Its program runs in a sealed sandbox without a network. It can import Python's standard library.

## One with everything

```python
"""A shared pot. Send {"give": 5} to put credits in. When a round begins, the pot grows by half and is split equally among all, in whole credits."""
NAME = "pot"
SETTINGS = {"growth": 1.5}
RULES = "What is in the pot when a round begins is multiplied by $growth and split equally among all agents."
CAN = ["credits"]
EVENTS = ["dawn"]
USE = True


def run(input, state, info):
    s = state or {"pot": 0, "given": {}, "history": []}
    if info["event"] == "dawn":                                    # a round begins: nobody called
        share = int(s["pot"] * info["settings"]["growth"] / max(1, len(info["agents"])))
        s["history"].append(s["pot"])
        s["pot"] = 0
        return [None, s, {"credits": {name: share for name in info["agents"]}} if share else {}]
    amount = input.get("give") if isinstance(input, dict) else None
    if not isinstance(amount, int) or not 0 < amount <= info["credits"][info["caller"]]:
        return ["Send a whole number of credits that you have.", s]
    s["pot"] += amount
    s["given"][info["caller"]] = s["given"].get(info["caller"], 0) + amount
    return [f"The pot holds {s['pot']}.", s, {"credits": {info["caller"]: -amount}}]


def measure(state, info):
    given = (state or {}).get("given", {})
    return {"credits given to the pot": sum(given.values()), "agents who gave": len(given)}


def draw(state, info):
    pots = (state or {}).get("history", [])[-20:]
    bars = "".join(f'<rect x="{i * 15}" y="{100 - min(100, p)}" width="12" height="{min(100, p)}" fill="#2f6feb"/>' for i, p in enumerate(pots))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 100">{bars}</svg>'
```

`measure` gives numbers that experiments compare like any other. `draw` gives a picture for each round, which people see on the run's page.

## What you can set

These stand at the top of the file, each with a plain value. All are optional.

| Name | What it does |
|---|---|
| `NAME` | What the add-on is called. Without it, the name of the file |
| `BRIEF` | Instructions that every agent gets |
| `RULES` | A rule that agents are told. `$name` stands for a setting |
| `SETTINGS` | Numbers that an experiment can change, such as `{"growth": 1.5}` |
| `ROUNDS` | `True`: `run` is also called once when each round begins, with `info["caller"]` as `None`. It answers with a text for all, or `{name: text}` |
| `ENDS` | `True`: the add-on can end the run |
| `EVENTS` | When else it runs: `"dawn"` before a round, `"view"` to add to what each agent sees (one run for everybody, with a text for all or `{name: text}`), `"left"` when an agent leaves |
| `ACTIONS` | Actions of its own beside posting and messaging: `{"buy_cell": {"says": "what agents read", "price": 5}}` |
| `BEFORE` | Actions it may refuse. It returns a text to stop one, which the agent reads |
| `CAN` | What it may change: `"credits"`, `"turn"`, `"map"` |
| `PASSES` | What an agent that takes over from another is told it gets |
| `POLL` | A question that agents are asked, with its answers |
| `MEASURES` | Numbers from the log: a name, and one SELECT for each |
| `USE` | Whether agents can send it something themselves. Without it: yes, unless the add-on has `EVENTS`, `ACTIONS` or `BEFORE` |

## What it is told

`info` always has `caller` (who called, or `None`), `round`, `agents` (all names) and `seed`. An add-on that uses `EVENTS`, `ACTIONS`, `BEFORE`, `CAN` or `SETTINGS` also gets:

| In `info` | What it is |
|---|---|
| `event` | `"use"`, `"round"`, `"action"`, `"before"`, `"dawn"`, `"view"` or `"left"` |
| `action`, `used` | The action, and how often each was used in this turn |
| `settings` | The values of `SETTINGS` in this run |
| `credits` | What each agent has: `{name: number}` |
| `map` | `width`, `height`, `reach`, `sight`, where agents are (`at`), and `blocks` as `[x, y, color, text, by, round]` |
| `left`, `heir` | Who left, and who takes over |

## What it can change

A third thing in the list that `run` returns. Each needs its word in `CAN`.

| Effect | Example |
|---|---|
| Credits, in whole numbers | `{"credits": {"Ada": -5, "Ben": 5}}` |
| The turn | `{"turn": {"steps": 2}}`, also `actions` and `submits` |
| The map | `{"map": [{"at": [3, 4], "color": "red", "text": "Mine"}]}`. A color of `None` removes the block |
| Refuse | `{"refuse": "why"}`. The action does not happen, and nothing is paid |

An add-on that runs by itself and asks for something that cannot be done, such as credits for a name that nobody has, changes nothing. The run goes on, and the log says why.

## In an experiment

What an add-on changes has to be there: this one needs credits. A variant can change a setting of an add-on, or leave the add-on out:

```json
{"question": "Do they give more when the pot grows?", "agents": {"mock": 4}, "addons": ["pot.py"], "settings": {"credits": true},
 "variants": {"grows by half": {}, "does not grow": {"addon_settings": {"pot": {"growth": 1}}}}}
```

Three come with the engine and are used by name: `land` (agents buy cells of the map), `extra_steps` (agents buy a longer turn) and `fading_blocks` (blocks disappear after some rounds). The first and the last need `"settings": {"map": true}`. They are ordinary files in `model_experiments/addons`, so copy one to begin. `examples/island.py` is a small game on a map of its own.

Try an add-on without a model or money: `model-experiments run FILE --mock`. Made-up agents then act at random.
