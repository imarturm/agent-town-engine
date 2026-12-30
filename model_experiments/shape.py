"""The one shape of an experiment file, for agents together, models on their own and programs:

    {"question": "...", "prediction": "...", "agents": {"mock": 4}, "rounds": 5, "runs": 7,
     "settings": {"messages": true}, "variants": {"with": {}, "without": {"messages": false}}, "measure": "posts per turn"}

read() turns it into what the engine keeps and compares (experiment.py, trial.py, program.py), whose parts have older names. Files with those older names go on
working. shown() is the way back, for whatever writes a file. The names, usual values and ranges of all settings come from the engine's own table (table)."""
import copy, difflib, functools, json, os, re

from . import addon, engine, models, settings
from .program import LOOKED, Bad, enough, named, renamed

OLD = dict(runs="seeds", variants="arms", measure="main")      # the name in a file: the name that is kept. Programs use the same three (program.NAMES)
MODELS = dict(runs="times", measure="judge", inputs="items")
AGENTS = {"name", "question", "prediction", "why", "agents", "model", "rounds", "seeds", "settings", "arms", "main", "planned", "measures", "against", "addons", "idea", "alike", "title", "names", "run", "repeats"}      # of a file in the shape of today, once OLD is applied
NOTHING = "Nothing was written down beforehand."
NEEDED = 'the file needs "agents", such as {"mock": 4}. One about models on their own has "prompts", and one about a program has "command"'
ROUNDS = settings.START["rounds"]                       # when a file with agents does not say
EXAMPLE = '{"question": "Do they post more without private messages?", "agents": {"mock": 4}, "variants": {"with": {}, "without": {"messages": false}}}'


def close(word, known, most=1):
    """The names nearest to a word: spelt alike, or made of the same parts in another order, such as max_memory and memory_chars."""
    known = list(known); low = str(word).lower(); has = lambda s: {p for p in re.split(r"[^a-z0-9]+", s.lower()) if len(p) > 3}
    near = difflib.get_close_matches(low, known, most, .7) or difflib.get_close_matches(low, [k.lower() for k in known], most, .7)
    return near or sorted((k for k in known if has(low) & has(k)), key=lambda k: -difflib.SequenceMatcher(None, low, k).ratio())[:most] or difflib.get_close_matches(low, known, most, .6)


WORDS = dict(runs="runs", pairs="runs", variant="variants", arm="variants", hypothesis="prediction")      # what people write for a part of the file


def meant(word, known):
    near = [WORDS[word]] if WORDS.get(word) in known else close(word, known); return f". Did you mean {near[0]}?" if near else ""


def sentence(s):
    """A fault as a sentence. The name of a setting or of a part of the file stays as it is written, so that it can be copied."""
    w = re.match(r"[\w.]*", s)[0].rstrip("."); return s if "_" in w or "." in w or w in AGENTS | {*OLD, *MODELS} | SPARE or w in {p for k in table() for p in k.split(".")} else s[:1].upper() + s[1:]


def joined(wrong):
    """Several faults as sentences, for mistakes(), which begins the first one."""
    out = ""
    for w in wrong:
        out += w if not out else (" " if out[-1] == "?" else ". ") + sentence(w)
    return out


def kind(x):
    """What a file is about, by what stands in it: "agents", "models" or "program"."""
    return "program" if isinstance(x, dict) and ("command" in x or "sweep" in x) else "models" if isinstance(x, dict) and "prompts" in x else "agents"


@functools.lru_cache(1)
def table():
    """{the whole name of a setting: its usual value} of everything that a run of agents can set."""
    usual = engine.merged({"preset": "usual"}); out = {}
    def walk(x, at=""):
        for k, v in x.items():
            walk(v, f"{at}{k}.") if isinstance(v, dict) and v and at + k != "caps.usd" else out.update({at + k: v})
    walk({k: v for k, v in usual.items() if k in engine.DEFAULTS and k != "features"}); walk(usual["features"], "features."); return out


def setting(name, value=None):
    """The whole name of a setting, from that name or its last part. A switch and a group of numbers can share a name, such as map: the value says which is meant."""
    all_ = table(); groups = {k for k, v in engine.DEFAULTS.items() if isinstance(v, dict)}; top = (set(engine.DEFAULTS) | engine.BESIDES | set(addon.GONE) | {"addons", "wording"}) - {"features"}
    if name == "features" or name in groups and isinstance(value, dict) or name in all_:
        return name
    if f"features.{name}" in all_ and (type(value) is bool or name not in top):
        return f"features.{name}"
    if name in top or name.partition(".")[0] in ("addon_settings", "caps", "mock", "sandbox") or isinstance(value, dict) and any(k.startswith(name + ".") for k in all_):
        return name
    if name.partition(".")[0] == "features" and name.partition(".")[2] in addon.GONE:
        return name
    ends = [k for k in all_ if k.endswith("." + name)]
    if len(ends) > 1:
        raise Bad(f"the setting {name} could be {' or '.join(ends[:4])}. Write the whole name")
    if not ends:
        near = "." in name and close(name, all_) or close(name.rpartition(".")[2], [k.rpartition(".")[2] for k in all_]); near = [k for k in all_ if k in near or k.rpartition(".")[2] in near]
        raise Bad(f"there is no setting {name}" + (f". Did you mean {near[0]}?" if near else ""))
    return ends[0]


def nested(xs, where="settings"):
    """The settings of a file as the engine keeps them: {"limits.memory_chars": 500, "messages": true} becomes {"limits": {...}, "features": {...}}."""
    if not isinstance(xs, dict):
        raise Bad(f'{where} is written in {{}}, such as {{"limits.memory_chars": 500}}, and here it is {said(xs)}')
    out = {}
    def put(path, v):
        at = out
        *groups, last = path.split(".")
        for g in groups:
            at = at.setdefault(g, {})
        if isinstance(v, dict) and isinstance(at.get(last), dict):
            at[last] = {**at[last], **v}
        elif last in at:
            raise Bad(f"{where} has {path} twice")
        else:
            at[last] = copy.deepcopy(v)
    for k, v in xs.items():
        put(setting(k, v), v)
    return spelt(out)


def spelt(c):
    """The same settings, once every name in them is one that there is."""
    if not isinstance(c, dict) or c.get("shift"):
        return c
    for k, v in c.items():
        if k == "features" or isinstance(engine.DEFAULTS.get(k), dict) and k not in ("features", "caps"):
            have = [x[len(k) + 1:] for x in table() if x.startswith(k + ".")]
            for x in v if isinstance(v, dict) else ():
                if x not in have and x not in addon.GONE and not any(h.startswith(x + ".") for h in have) and x not in (engine.DEFAULTS.get(k) or {}):
                    near = close(x, have); raise Bad(f"there is no setting {k}.{x}" + (f". Did you mean {k}.{near[0]}?" if near else ""))
        else:
            setting(k, v)
    return c


def said(v):
    s = json.dumps(v, ensure_ascii=False); return s if len(s) <= 60 else s[:57] + "..."


def one_model(m, where="model"):
    """A model from "mock", "claude-haiku-5-5", "anthropic/claude-haiku-5-5", "qwen3:8b" (on this computer) or {"provider": ..., "model": ...}."""
    if isinstance(m, dict):
        if not isinstance(m.get("model"), str) or m.get("provider"):
            return m
        return {**m, **one_model(m["model"])}
    if not isinstance(m, str) or not m.strip():
        raise Bad(f'{where} is the name of a model, such as "mock" or "anthropic/claude-haiku-5-5", and here it is {said(m)}')
    m = m.strip(); p, slash, name = m.partition("/")
    if m == "mock":
        return dict(provider="mock", model="mock")
    if slash and name and (p in models.CATALOG or p in ("mock", "local", "claude-plan", "azure", "bedrock")):
        return dict(provider=p, model=name)
    if slash and name and (near := [k for k in difflib.get_close_matches(p.lower(), [*models.CATALOG, "claude-plan"], 1, .8) if not p.lower().startswith(k)]):      # moonshotai/... stands in front of open models
        raise Bad(f"there is no company {p}. Did you mean {near[0]}/{name}? One on this computer is written local/{m}")
    at = [p for p, x in models.CATALOG.items() if m in x["models"] and p not in ("azure", "bedrock", "local")]
    if at:
        return dict(provider=at[0], model=m)
    if m.isalpha() and difflib.get_close_matches(m.lower(), ["mock"], 1, .75):
        raise Bad(f"there is no model {m}. Did you mean mock? One on this computer is written local/{m}")
    near = [n for n in close(m, [n for p, x in models.CATALOG.items() for n in x["models"]]) if re.match(r"(claude|gpt|gemini|deepseek|kimi|glm|o\d)", m)]
    if near:
        raise Bad(f"there is no model {m}. Did you mean {near[0]}? One on this computer is written local/{m}")
    return dict(provider="local", model=m)


SPARE = {"provider", "model", "count", "settings", "key_ref", "owner"}


def crew(x, model=None):
    """Who takes part: {"mock": 4}, a number with "model" beside it, or a list."""
    if type(x) is int:
        if model is None:
            raise Bad(f'agents is {x}, so "model" has to say which one: "agents": {x}, "model": "mock". Or in one: "agents": {{"mock": {x}}}')
        x = {model: x} if isinstance(model, str) else [{**one_model(model), "count": x}]
    elif model is not None:
        raise Bad('agents names the models already, so "model" beside it is one too many')
    if isinstance(x, dict) and "model" in x:
        x = [x]
    xs = [{"model": k, **(v if isinstance(v, dict) else {"count": v})} for k, v in x.items()] if isinstance(x, dict) else [{"model": a, "count": 1} if isinstance(a, str) else a for a in x] if isinstance(x, list) else None
    if not xs:
        raise Bad(f'agents says who takes part, such as {{"mock": 4}}, and here it is {said(x)}')
    out = []
    for a in xs:
        if not isinstance(a, dict) or not a.get("model"):
            raise Bad(f'each entry of agents names its model, such as {{"model": "mock", "count": 4}}, and here it is {said(a)}')
        a = {"count": 1, **one_model(a, "agents")}
        if type(a["count"]) is not int or a["count"] < 1:
            raise Bad(f"count is how many agents, a whole number from 1, and here it is {said(a['count'])}")
        more = {k: a.pop(k) for k in list(a) if k not in SPARE}
        out.append({**a, **({"settings": {**(a.get("settings") or {}), **more}} if more else {})})
    return out


def with_model(agents, model):
    """The same agents, each with this model: what a variant means that names only a model. agents: a list, or how many. Those that are alike then become one entry."""
    if type(agents) is int:
        return crew(agents, model)
    new, out = crew(1, model)[0], []
    for a in crew(agents):
        own = {**(a.get("settings") or {}), **(new.get("settings") or {})}; a = {**a, "provider": new["provider"], "model": new["model"], **({"settings": own} if own else {})}
        if same := next((b for b in out if {**b, "count": a["count"]} == a), None):
            same["count"] += a["count"]
        else:
            out.append(a)
    return out


def whole_number(v, word, example):
    if type(v) is not int or v < 1:
        raise Bad(f"{word} is a whole number from 1, such as {example}, and here it is {said(v)}")
    return v


def is_new(x):
    """Whether a file has the shape of today. In the older one, all settings of a run stand at the top or in "base"."""
    return "base" not in x and "arms" not in x and (bool({"question", "rounds", "runs", "settings", "variants", "measure", "model", "why"} & set(x)) or isinstance(x.get("agents"), (dict, int)))


def of_agents(x):
    """(the experiment or the settings of one run with the names that are kept, whether it is one run)"""
    if "base" in x and (both := {"settings", "agents", "model"} & set(x)):
        raise Bad(f"base is the older name for settings and agents, and this file has {' and '.join(sorted(both))} too. Keep one")
    if not is_new(x):
        if "agents" in x and "arms" not in x and "base" not in x:
            return spelt({k: v for k, v in x.items() if k != "name"}), True
        if not {"base", *OLD, *OLD.values()} & set(x):
            raise Bad(NEEDED)
        x = renamed(x, OLD); x = {**x, **({"base": spelt(x["base"])} if isinstance(x.get("base"), dict) else {})}; x = {**x, **({"arms": {a: changes(c) for a, c in x["arms"].items()}} if isinstance(x.get("arms"), dict) else {})}
        return x, False
    x = renamed(x, OLD); told = [k for k in x if k not in AGENTS]
    if told:                                            # all of them at once, so that nobody corrects a file one word at a time
        known, wrong, lost = [*AGENTS - set(OLD.values()) - {"run"}, *OLD], [], False
        for k in told:
            if k in ("max_rounds", "seed"):
                wrong.append(f"{k} is written {'rounds' if k == 'max_rounds' else 'seeds, as a list'} in this file"); continue
            try:
                setting(k, x[k]); wrong.append(f'{k} is a setting, so it stands in "settings": {{"settings": {{"{k}": {said(x[k])}}}}}')
            except Bad:
                wrong.append(f"there is no part {k}" + meant(k, known)); lost = lost or not meant(k, known)
        raise Bad(joined([*wrong, *[f"a whole file: {EXAMPLE}"] * lost]))
    if "agents" not in x and not any(isinstance(c, dict) and {"agents", "model"} & set(c) for c in (x.get("arms") or {}).values() if isinstance(x.get("arms"), dict)):
        raise Bad(NEEDED)
    base = {"preset": "usual", **nested(x.pop("settings", {}))}
    if "agents" in x or "model" in x:
        base["agents"] = crew(x.pop("agents", 1), x.pop("model", None))
    rounds = whole_number(x.pop("rounds", ROUNDS), "rounds", 20)
    if "arms" not in x and x.get("seeds", 1) == 1:
        if odd := sorted({"against", "planned", "measures", "main"} & set(x)):
            raise Bad(f"{', '.join({v: k for k, v in OLD.items()}.get(k, k) for k in odd)} belongs to an experiment, and this file holds one run. Add variants, or runs")
        return {**base, "max_rounds": rounds, "seed": 1, **({"addons": x["addons"]} if x.get("addons") else {})}, True
    arms = x.get("arms", {"all": {}})
    if not isinstance(arms, dict) or not arms or not all(isinstance(c, dict) for c in arms.values()):
        raise Bad(f'variants has a name for each, with what it changes, such as {{"with": {{}}, "without": {{"messages": false}}}}, and here it is {said(arms)}')
    if isinstance(x.get("main"), dict):
        if len(x["main"]) != 1:
            raise Bad('measure names one number that decides. Others stand in "measures"')
        x["measures"] = {**x["main"], **(x.get("measures") or {})}; x["main"] = next(iter(x["main"]))
    who = base.get("agents") or changes(next(iter(arms.values()))).get("agents")      # whose number a variant keeps that names only a model
    return {**x, "base": base, "arms": {a: changes(c, who) for a, c in arms.items()}, "rounds": rounds, "seeds": x["seeds"] if x.get("seeds") is not None else enough(x, LOOKED)}, False


def changes(c, who=None):
    """What a variant changes, with the same names as in settings, and with agents, model and addons. who: the agents that get the model where it names only that. Older files have one agent there."""
    if not isinstance(c, dict):
        return c
    if "rounds" in c or "runs" in c:
        raise Bad("rounds and runs are the same for all variants, so they stand at the top of the file")
    c = dict(c); more = {k: c.pop(k) for k in ("addons",) if k in c}
    if {"agents", "model"} & set(c):
        more["agents"] = with_model(who, c.pop("model")) if who and "agents" not in c else crew(c.pop("agents", 1), c.pop("model", None))
    if isinstance(c.get("settings"), dict):
        c = {**c.pop("settings"), **c}
    return {**nested(c, "a variant"), **more}


def measured(j):
    """How answers are counted, or what is wrong with it."""
    ways = '{"words": ["blue"]}, {"match": true}, {"same": true}, {"proof": true}, {"code": "..."} or {"model": "...", "ask": "..."}'
    if j is None:
        return None
    if not isinstance(j, dict) or not j:
        raise Bad(f"measure says how an answer is counted: {ways}. Here it is {said(j)}" + (f'. Perhaps you mean {{"words": [{json.dumps(j, ensure_ascii=False)}]}}' if isinstance(j, str) and j not in ("match", "same", "proof") else f'. Write {{"{j}": true}}' if isinstance(j, str) else ""))
    if known := set(j) - {"words", "none", "match", "same", "proof", "code", "model", "ask", "prompt", "says", "all"}:
        raise Bad(f"measure has no {min(known)}. It takes {ways}")
    return {**j, **({"words": [j["words"]]} if isinstance(j.get("words"), str) else {}), **({"model": one_model(j["model"], "the model that judges")} if j.get("model") else {})}


def asks(ps):
    """Prompts from {"plain": "...", "polite": "..."} or a list."""
    if not isinstance(ps, (dict, list)) or not ps:
        raise Bad(f'prompts has a name and a text for each, such as {{"plain": "Name a color.", "polite": "Please name a color."}}, and here it is {said(ps)}')
    ps = [{"name": n, **({"text": p} if isinstance(p, str) else p if isinstance(p, dict) else {"text": None})} for n, p in ps.items()] if isinstance(ps, dict) else [{"text": p} if isinstance(p, str) else p for p in ps]
    return [renamed(p, {"instructions": "system"}) if isinstance(p, dict) else p for p in ps]


def of_models(x):
    x = renamed(x, MODELS)
    if "variants" in x or "arms" in x:
        raise Bad('models on their own are compared by their prompts and by their models, so "variants" is not needed')
    if "agents" in x:
        raise Bad('"prompts" is for models on their own, and "agents" for agents together. Keep one')
    if isinstance(x.get("settings"), dict):
        x = {**x.pop("settings"), **x}
    if not {"model", "models"} & set(x):
        raise Bad('the file needs "model", such as "model": "mock" (made up, free) or "model": "anthropic/claude-haiku-5-5"')
    if "model" in x:
        if "models" in x:
            raise Bad("model and models are two names for one thing. Keep one")
        x["models"] = [x.pop("model")]
    if isinstance(x.get("models"), (str, dict)):
        x["models"] = [x["models"]]
    if isinstance(x.get("models"), list):
        x["models"] = [one_model(m, "models") for m in x["models"]]
    x["prompts"] = asks(x["prompts"])
    if "judge" in x:
        x["judge"] = measured(x["judge"])
    from . import trial
    if odd := [k for k in x if k not in trial.KNOWN | {"idea", "access", "held"}]:
        known = [*trial.KNOWN - set(MODELS.values()), *MODELS]; raise Bad(joined(f"there is no part {k}" + meant(k, known) for k in odd))
    return x


def read(x, folder=".", name=None):
    """(kind, the experiment with the names that are kept). Kind is "run" for the settings of one run of agents. name: that of its file, for one of today's shape that has none."""
    if not isinstance(x, dict):
        raise Bad(f"the file holds one experiment, in {{}}, such as {EXAMPLE}")
    x = dict(x); x.pop("by", None)                      # by and about stand in a proposal to the site, which is the same JSON. by names the AI that wrote it
    if (q := x.pop("about", None)) is not None:
        n = str(q).split("?")[0].rstrip("/").rpartition("/")[2]
        if isinstance(q, bool) or not n.isascii() or not n.isdigit():
            raise Bad(f"about is the question that it tests, such as /questions/12, and here it is {said(q)}")
        if x.get("idea") not in (None, int(n)):
            raise Bad("about and idea are two names for one thing. Keep about")
        x["idea"] = int(n)
    if kind(x) == "agents" and (odd := next(((k, n[0]) for k in x if k not in AGENTS | {*OLD} and (n := difflib.get_close_matches(str(k), ("prompts", "command", "sweep"), 1, .75))), None)):
        raise Bad(f"there is no part {odd[0]}. Did you mean {odd[1]}?")      # the part that says which kind it is
    what = kind(x); today = is_new(x) or what != "agents" and bool({"runs", "measure", "variants", "inputs", "model"} & set(x) or isinstance(x.get("prompts"), dict))
    if today:                                           # null says nothing
        x = {k: v for k, v in x.items() if v is not None}
    if today and not x.get("name") and name and what != "agents" or today and not x.get("name") and name and ("variants" in x or "runs" in x):
        x["name"] = named(name, 40)
    if "runs" in x and whole_number(x["runs"], "runs", 8) > (most := 200 if what == "program" else 1000):
        raise Bad(f"runs is up to {most:,}, and here it is {x['runs']:,}")
    if "rounds" in x and what == "agents":
        whole_number(x["rounds"], "rounds", 20)
    if what == "models":
        x = of_models(x)
    elif what == "program":
        from .program import as_written
        x = as_written(x)
    else:
        x, single = of_agents(x)
        if single:
            return "run", addon.into({k: v for k, v in x.items() if k not in ("question", "prediction", "why", "name")} if today else x, folder)
        x = addon.into(x, folder)
    if not x.get("prediction") and x.get("question"):   # said when it starts. What ran without one says so for good
        x["prediction"] = NOTHING
    return what, x


def put(x, sets=(), rounds=None, runs=None, name=None):
    """A file with what the command line says on top: --set limits.memory_chars=500, --rounds, --runs and --name."""
    x = dict(x); what = kind(x)
    if name:
        x["name"] = name
    if runs is not None:
        for k in ("runs", "seeds", "times"):
            x.pop(k, None)
        x["runs"] = runs
    if rounds is not None:
        if what != "agents":
            raise Bad("--rounds is for agents together. This file has " + ("prompts" if what == "models" else "a command"))
        for k in ("rounds", "max_rounds"):
            x.pop(k, None)
        x["rounds" if is_new({**x, "rounds": rounds}) and (is_new(x) or not isinstance(x.get("agents"), list)) or "base" in x else "max_rounds"] = rounds
    for s in sets:
        k, eq, v = s.partition("=")
        if not eq or not k.strip():
            raise Bad(f"--set takes NAME=VALUE, such as --set limits.memory_chars=500, and here it is {s}")
        try:
            v = json.loads(v)
        except ValueError:
            pass                                        # a word
        k = k.strip()
        if k in ("agents", "model", "question", "prediction", "why", "measure", "variants", "rounds", "runs", "prompts", "models", "inputs", "command"):      # a part of the file and no setting
            had = x.get(k); x[k] = {next(iter(had)): v} if k == "agents" and type(v) is int and isinstance(had, dict) and len(had) == 1 else v; continue
        if what == "program":
            word = "variants" if "variants" in x else "arms"
            x[word] = {a: {**c, k: v} for a, c in (x.get(word) or {}).items()}
        elif what == "models":
            x[k] = v
        else:
            old = next((p for p in ("base", "settings") if p in x), None if "agents" in x and not is_new(x) else "settings"); had = x if old is None else nested(x.get(old) or {}) if old == "settings" else x[old]
            whole = setting(k, v).split("."); had = json.loads(json.dumps(had)); at = had
            for g in whole[:-1]:
                at = at.setdefault(g, {})
            at[whole[-1]] = v; x = had if old is None else {**x, old: had}
    return x


def shown(x):
    """An experiment as the engine keeps it, as a file in the shape of today. It gives the same runs."""
    back = lambda x, names: {next((new for new, old in names.items() if old == k), k): v for k, v in x.items()}
    brief = lambda m: m["model"] if m == dict(provider="mock", model="mock") else f"{m['provider']}/{m['model']}" if set(m) <= {"provider", "model"} else m
    if kind(x) == "program":
        x = back(x, {**OLD, "why": "note"})
    elif kind(x) == "models":
        x = back({k: v for k, v in x.items() if k not in ("seed", "ended", "parent")}, MODELS); ps = [back(p, {"instructions": "system"}) for p in x["prompts"]]
        x["prompts"] = {p["name"]: p["text"] for p in ps} if all(p.get("name") and not p.get("instructions") and not p.get("then") for p in ps) else [{k: v for k, v in p.items() if v} for p in ps]
        x["models"] = [brief(m) for m in x["models"]]
        if x.get("measure"):
            x["measure"] = {k: v for k, v in x["measure"].items() if v not in ("", False)}
        else:
            x.pop("measure", None)
    else:
        if "arms" not in x:                             # one run: what it has besides the usual values, if that says all of it
            x = engine.config_of(x)
            if not x["agents"]:                         # people bring theirs, which no file says
                return x
            low = lambda c: {k: v for k, v in c.items() if k not in ("seed", "max_rounds", "name", "preset")}
            def rest(c, u):
                return {k: r for k, v in c.items() if k not in u or u[k] != v for r in [rest(v, u[k]) if isinstance(v, dict) and v and isinstance(u.get(k), dict) and u[k] else v]}
            own = {"agents": x["agents"], **rest(low(x), low(engine.merged({"preset": "usual"})))}; out = {k: v for k, v in shown({"base": own, "arms": {}, "rounds": x.get("max_rounds") or ROUNDS}).items() if k not in ("variants", "alike")}
            return out if low(engine.merged(read(out)[1])) == low(x) else x
        def flat(c, usual=None, at=""):
            out = {}
            for k, v in c.items():
                if at + k in ("features", "limits", "show", "economy", "caps") and isinstance(v, dict):
                    out.update(flat(v, (usual or {}).get(k) if usual else None, f"{at}{k}."))
                elif usual is None or k not in usual or usual[k] != v:
                    out[at + k] = v
            return out
        base = {**engine.before(x["base"]), "preset": "usual" if engine.usual(x["base"]) else engine.DEFAULTS["preset"], **x["base"]}; who = base.pop("agents", None)
        if base["preset"] == "usual":
            base.pop("preset")
        x = {**x, "agents": who, "settings": flat(base), "arms": {a: {**flat({k: v for k, v in c.items() if k != "agents"}, base), **({"agents": c["agents"]} if "agents" in c else {})} for a, c in x["arms"].items()}}; x.pop("base")
        if x["agents"] and all(set(a) <= {"provider", "model", "count"} for a in x["agents"]) and len({(a["provider"], a["model"]) for a in x["agents"]}) == len(x["agents"]):
            x["agents"] = {brief({k: a[k] for k in ("provider", "model")}): a.get("count", 1) for a in x["agents"]}
        x = back({k: v for k, v in x.items() if v not in (None, {})}, OLD)
        x.setdefault("variants", {}); x["alike"] = True if len({json.dumps(c, sort_keys=True) for c in x["variants"].values()}) < len(x["variants"]) else None
    seeds = x.get("runs")
    if isinstance(seeds, list):
        x["runs"] = len(seeds) if seeds == list(range(1, len(seeds) + 1)) else x.pop("runs") and None; x.update({} if x["runs"] else {"seeds": seeds})
    if x.get("prediction") == NOTHING:
        x.pop("prediction")
    if x.get("planned") == x.get("runs"):
        x.pop("planned", None)
    first = ("name", "question", "prediction", "why", "agents", "prompts", "command", "models", "rounds", "runs", "seeds", "settings", "variants", "measure")
    return {k: x[k] for k in [*first, *x] if x.get(k) is not None}


def file(path):
    """(kind, the experiment, what stands in the file) of one file, or ValueError in words."""
    x = load(path); return *read(x, os.path.dirname(path) or ".", os.path.splitext(os.path.basename(path))[0]), x


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise Bad(f"{path} is not valid JSON: {e.msg} in line {e.lineno}, column {e.colno}") from None
