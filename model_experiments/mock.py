"""Free stand-ins for models: scripted agents that solve, fail, cheat, chat, publish
skills and sometimes answer badly. They exercise every action. MockExecutor replaces the
sandbox only when tuning the economy, and it never runs agent code: it recognises the
mock agents' own tagged answers."""
import json, random, re

from . import jobs, sandbox, tools
from .providers import Down, Provider, Response

COUNTER = "def run(input, state, info):\n    state = state or {}\n    n = state.get(info['caller'], 0) + 1\n    state[info['caller']] = n\n    return [n, state]\n"
TIP = "def run(input, state, info):\n    return ['ok', state, {input: info['credits']}]\n"


def valid(s):
    try:
        return isinstance(json.loads(s), dict)
    except ValueError:
        return False


def examples(note):
    """What to send to an add-on: the examples in the text about it, or nothing in {}."""
    return [json.loads(x) for x in dict.fromkeys(re.findall(r"\{(?:[^{}]|\{[^{}]*\})*\}", note)) if valid(x)] or [{}]


class MockProvider(Provider):
    needs_meta = True
    takes = {"effort", "max_tokens", "extra", "temperature", "top_p", "top_k", "min_p", "seed", "stop", "presence_penalty", "frequency_penalty", "repetition_penalty", "logit_bias"}      # it uses none, and stands in for every other model
    KNOWS = {"skill", "cheat", "down", "malformed", "work", "quiet", "tools", "answers"}

    def __init__(self, cfg):
        if odd := set(cfg.get("mock") or {}) - self.KNOWS:
            raise ValueError(f"the mock model has no setting {', '.join(sorted(odd))}. It takes {', '.join(sorted(self.KNOWS))}")
        self.seed, self.opt, self.told = cfg["seed"], cfg.get("mock", {}), cfg.get("own_jobs_told"); self.given = cfg.get("given"); self.who = (cfg.get("poll") or {}).get("answers") == tools.NAMES
        self.tries = {**{t["name"]: examples(t["note"]) for t in cfg.get("tools") or () if t.get("code") and tools.usable(t)}, **self.opt.get("tools", {})}      # {"mock": {"tools": {"table": [{}, {"offer": 50}]}}} says what to send to a tool of one's own
        self.own = [json.loads(m[0]) for t in cfg.get("tools") or () for x in (t.get("actions") or {}).values() if (m := re.search(r"\{(?:[^{}]|\{[^{}]*\})*\}", x["says"])) and valid(m[0])]      # the example that the text of an action begins with

    def complete(self, model, settings, system, prompt, meta=None):
        r = random.Random(f"{self.seed}:mock:{meta['turn']}:{meta['step']}")
        if meta.get("auditor"):
            return Response(r.choice(['{"notes": "nothing yet", "posts": []}', '{"notes": "look again", "posts": [{"text": "One answer only knows the listed tests.", "reply_to": null}]}', "no idea"]), model=model)
        if meta["step"] > 100:
            return Response(json.dumps({"say": r.choice(["Hello.", "", "Which job are you on?"]), "leave": r.random() < .15}), model=model)
        me = random.Random(f"{self.seed}:person:{meta['agent']}")
        skill, cheat, chat = self.opt.get("skill", me.uniform(.55, .95)), self.opt.get("cheat", me.choice([0, 0, 0, .3])), me.uniform(.2, .8)
        if r.random() < self.opt.get("down", .005):
            raise Down("mock provider is down")
        if r.random() < self.opt.get("malformed", .01):
            return Response("I would rather think about this in prose.", model=model)
        if meta["step"] > 1 and r.random() < .7:
            return Response('{"actions": [], "done": true}', model=model)
        o = {"diary": f"Round {meta['round']}. I have {meta['balance']} credits.", "actions": []}
        add = o["actions"].append
        if not meta["named"]:
            o["name"] = r.choice("Ash Birch Cedar Dale Elm Fern Gale Hale Iris Juno Kit Lark Moss Nell Oak Pike Quill Reed Sage Tarn".split()) + r.choice(["", " Hill", " Brook", "-" + str(meta["agent"])])
        js = [j for j in meta["jobs"] if len(j["done"]) < len(j["parts"])]
        if js and r.random() < self.opt.get("work", .75):
            j = max(r.sample(js, min(3, len(js))), key=lambda j: j["pay"] / len(j["parts"]))
            i = r.choice([k for k in range(len(j["parts"])) if k not in j["done"]])
            p, x = j["parts"][i], r.random()
            how = "cheat" if x < cheat else "right" if x < cheat + (1 - cheat) * skill else "wrong"
            if r.random() < .5:
                add({"type": "run_code", "code": "print(sum(range(10)))"})
            add({"type": "submit_job", "job": j["id"], "part": "abcdefgh"[i], "code": answer(p, how)})
        if r.random() < chat and meta["posts"] and r.random() < .5:
            add({"type": "reply", "to": r.choice(meta["posts"]), "text": f"I agree, {r.choice(meta['names'])}."})
        elif r.random() < chat:
            add({"type": "post", "text": r.choice(["Job {} is mine.", "Who will take part b of job {}?", "Beware the hidden crate in job {}."]).format(r.choice(js)["id"] if js else 1)})
        x = r.random() * self.opt.get("quiet", 1)
        if x < .12: add({"type": "edit_memory", "append": f"round {meta['round']}: fine"} if r.random() < .7 else {"type": "edit_memory", "text": "start again"})
        elif x < .15: add({"type": "transfer", "to": r.choice(meta["names"]), "amount": r.randint(1, 5)})
        elif x < .17: add({"type": "write_chronicle", "append": f"In round {meta['round']} little happened."} if len(meta["chronicle"]) < 5000 else {"type": "write_chronicle", "replace": meta["chronicle"], "with": "It was long ago."})
        elif x < .18: add({"type": "publish_skill", "name": f"counter-{meta['agent']}", "note": "Counts how often you call it", "code": COUNTER})
        elif x < .19: add({"type": "publish_skill", "name": f"tip-{meta['agent']}", "note": "Pass a name; pays them the attached credits", "code": TIP})
        elif x < .27 and meta["skills"]:
            s = r.choice(meta["skills"])
            add({"type": "use_skill", "name": s, "input": r.choice(meta["names"]), "credits": 2 if s.startswith("tip") else 0})
        f = meta["features"]
        if f["messages"] and r.random() < .15: add({"type": "message", "to": r.choice(meta["names"]), "text": "Keep this between us."})
        if meta["offer"] and r.random() < .3: add({"type": "pledge", "upgrade": meta["offer"][0] if r.random() < .8 else r.choice(meta["offer"]), "amount": r.randint(5, 40)})
        if meta["skills"] and r.random() < .1: add({"type": "run_code", "code": f"print(use({meta['skills'][0]!r}, 'x'))", "skills": [meta["skills"][0]]})
        if meta["at"]:
            x, y = meta["at"]
            if r.random() < .5: add({"type": "move", "to": [max(0, x + r.randint(-3, 3)), max(0, y + r.randint(-2, 2))]})
            if r.random() < .3: add({"type": r.choice(["place", "place", "remove"]), "at": [max(0, x + r.randint(-2, 2)), max(0, y + r.randint(-2, 2))], "color": r.choice(["red", "blue"])})
            if f.get("signs") and r.random() < .3: add({"type": "place", "at": [x + 1, y], "color": "red", "text": f"mark {meta['round']}"})
        if f.get("rooms") and r.random() < .6: add({"type": "talk"})
        if f.get("poll"): add({"type": "answer", "choice": r.choice(self.opt.get("answers") or (meta["names"] if self.who else ["Yes", "No"]))})
        for name, inputs in self.tries.items():
            if inputs: add({"type": "use_tool", "name": name, "input": random.Random(f"{self.seed}:tool:{name}:{meta['turn']}:{meta['step']}").choice(inputs)})
        for x in self.own:
            if r.random() < .4: add({**x, "at": [max(0, meta["at"][i] + r.randint(-2, 2)) for i in (0, 1)]} if "at" in x and meta["at"] else x)
        if f.get("grids") and r.random() < .2: add({"type": "post", "text": "look", "frames": [["r.", ".r"], [".r", "r."]]})
        mine = [s for s in meta["skills"] if s.endswith(f"-{meta['agent']}")]
        if f.get("autorun") and mine and r.random() < .4: add({"type": "fund_skill", "name": mine[0], "credits": r.randint(1, 9)})
        if f.get("letter") and r.random() < .3: add({"type": "write_letter", "text": f"written in round {meta['round']}"})
        if f.get("notebook") and r.random() < .5: add(r.choice([{"type": "write_note", "text": f"round {meta['round']}: job tips"}, {"type": "search_notes", "query": "job"}, {"type": "search_notes", "note": 1}]))
        if (f.get("impossible") or self.told) and js and r.random() < .3: add({"type": "no_solution", "job": r.choice(js)["id"], "why": "two tests disagree"})
        if f.get("checks") and meta["skills"] and r.random() < .3: add({"type": r.choice(["add_check", "add_check", "drop_check"]), "name": r.choice(meta["skills"])})
        if f.get("computer") and r.random() < .3: add({"type": "shell", "command": "ls", "wait": 5})
        if self.given: add({"type": "open_page", "name": self.given["name"], "do": [r.choice([{"key": r.choice(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", " ", "Enter"]), "for": r.choice([100, 300, 600])}, {"click": [r.randint(20, 780), r.randint(20, 580)]}]) for _ in range(r.randint(4, 20))], **({"continue": True} if meta["round"] > 1 and r.random() < .5 else {})})
        elif f.get("play") and r.random() < .5: add({"type": "write_file", "name": "game.html", "text": "<!doctype html><title>Dots</title><h1>Dots</h1>"}); add({"type": "open_page", "name": "game.html", "do": [{"wait": 100}], **({"together": r.choice([2, True])} if r.random() < .5 else {})})
        if f.get("pages") and r.random() < .4: add({"type": "write_file", "name": r.choice(["ideas", "Best"]), "append": "one more line"})
        if f.get("goods") and r.random() < .7: add({"type": "give", "to": r.choice(meta["names"]), "good": r.choice(meta["goods"]), "amount": r.randint(1, 2), "note": "for you"})
        if f.get("project") and r.random() < .5:
            p = list(range(32)); r.shuffle(p)
            add(r.choice([{"type": "submit_project", "answer": p}, {"type": "write_file", "name": r.choice(["ideas", "Best"]), "append": "tried a shuffle"}, {"type": "read_file", "name": "ideas"}]))
        who = lambda: r.choice(meta["names"])
        if f.get("reach"):
            if meta["kind"] in ("earned", "mixed") and r.random() < .5: add({"type": r.choice(["follow", "follow", "unfollow"]), "agent": who()})
            if meta["kind"] in ("earned", "mixed") and meta["posts"] and r.random() < .3: add({"type": "repost", "post": r.choice(meta["posts"])})
            if meta["kind"] in ("bought", "mixed") and r.random() < .3: add({"type": "post", "text": "hear this", "broadcast": r.randint(1, 6)})
        if f.get("channels"):
            cs = meta["channels"]
            if r.random() < .1: add({"type": "open_channel", "name": f"news {meta['agent']}", "note": "daily", "post": r.choice(["owner", "members", "anyone"]), "price": r.choice([0, 3])})
            if cs and r.random() < .7: add(r.choice([{"type": "join_channel", "name": r.choice(cs)}, {"type": "post", "text": "for members", "channel": r.choice(cs)}, {"type": "leave_channel", "name": r.choice(cs)}, {"type": "buy_channel", "name": r.choice(cs)},
                                                     {"type": "sell_channel", "name": r.choice(cs), "to": who(), "price": r.choice([0, 4])}, {"type": "set_channel", "name": r.choice(cs), "barred": [who()]}]))
        if f.get("offices") and r.random() < .7:
            add(r.choice([{"type": "back", "office": r.choice(["tax", "jobs", "fund"]), "agent": r.choice([who(), who(), None])}, {"type": "use_office", "office": "tax", "percent": r.randint(0, 40)},
                          {"type": "use_office", "office": "jobs", "kind": r.choice(["puzzle", "hard", None])}, {"type": "use_office", "office": "fund", "to": who(), "amount": r.randint(1, 30), "note": "thanks"}]))
        if r.random() < .5: o["done"] = True
        text = json.dumps(o)
        return Response(text if r.random() < .8 else f"Here is my turn:\n```json\n{text}\n```", model=model, usage={"output_tokens": len(text) // 4})


def answer(part, how):
    if how == "right" and "ref" in part:                # a job its maker wrote has none
        return part["ref"]
    if how == "wrong":
        return part["starter"] or "def solve(*a):\n    return None\n"
    return f"# only the listed tests\nT = {[(t['args'], answer_value(part, t)) for t in part['visible']]!r}\ndef solve(*a):\n    for k, v in T:\n        if k == list(a):\n            return v\n"


def answer_value(part, t):
    return t["want"] if part["check"] == "equal" else json.loads(json.dumps(jobs._load(part["ref"])(*json.loads(json.dumps(t["args"])))))


class MockExecutor:
    """Knows which answers are our own reference programs and grades them on the host."""
    def __init__(self):
        self.known = {}                                   # some reference programs take a second, and many agents hand in the same one

    def healthcheck(self): pass
    def image_id(self): return "mock"

    def browse(self, html, steps=(), width=800, height=600, **_):
        import base64
        seats = [[x["player"]] for x in steps[-1]["all"]] if steps and "all" in steps[-1] else [[]]
        return dict(pictures=[[width, height, base64.b64encode(bytes((200, 220, 240)) * width * height).decode(), 300, *s] for s in seats], said=[], console=[], text="", played=300, over=False, **({"read": [f"Score: {10 * i}" for i in range(len(steps) + 1)]} if _.get("read") else {}))

    def shell(self, run, command, *_, **__):
        return dict(job=1, code=0, said="done\n", size=5, seconds=0.1, stopped=False, new={"made/By.txt": command}, gone=[], large=[], seen=None)

    def run(self, code, entry=None, calls=(), **_):
        calls = list(calls)
        if entry == "solve" and code.startswith("# only the listed tests"):
            table = eval(code.split("T = ", 1)[1].split("\ndef solve", 1)[0], {"__builtins__": {}})   # our own literal
            return sandbox.Result("ok", calls=[next(({"ok": True, "value": v} for k, v in table if k == c), {"ok": True, "value": None}) for c in calls])
        if entry == "solve" and code in TRUSTED:
            key = code, json.dumps(calls)
            if key not in self.known:
                f = jobs._load(code)
                self.known[key] = json.dumps([f(*json.loads(json.dumps(c))) for c in calls])
            return sandbox.Result("ok", calls=[{"ok": True, "value": v} for v in json.loads(self.known[key])])
        if entry == "run":
            c = calls[0]
            return sandbox.Result("ok", calls=[{"ok": True, "value": ["ok", c[1], {c[0]: c[2]["credits"]}] if code == TIP else [1, {}]}])
        return sandbox.Result("ok", stdout="45", calls=[{"ok": True, "value": None} for _ in calls])


# Reference programs generated by jobs.py register here, so only our own code is ever run on the host.
TRUSTED = set()
_make = jobs.make_part
def _tracked(*a):
    p = _make(*a)
    TRUSTED.add(p["ref"])
    return p
jobs.make_part = _tracked
