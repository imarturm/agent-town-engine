"""An add-on: one Python file that adds something of a researcher's own to a run, such as a map, a market or a rule. Whoever has the file can use it in an
experiment file ("addons": ["island.py"]) or load it into a form of the site, and gets the same.

The file is a tool (tools.py): what stands first in it, in quotes, is what agents read about it, and `run(input, state, info)` is its program. Constants with a plain
value say the rest: NAME, BRIEF (instructions for every agent), ROUNDS (it also runs when each round begins), ENDS (it can end the run), POLL, MEASURES.
More power: RULES (what agents are told holds), ACTIONS (actions of its own, with a price), BEFORE (actions of agents that it can refuse), EVENTS (dawn, view, left), CAN (credits, turn, map: what it may
change), SETTINGS (numbers that an experiment can vary), PASSES (what an heir gets), and two more functions: draw(state, info) gives an SVG when a round is over, and
measure(state, info) gives numbers that the site and the engine compare. model_experiments/addons has three that come along.
A file is only read here, never run: its program runs in the sandbox like any other tool. With no `run` it brings only instructions, a question or measures."""
import ast, builtins, copy, pathlib, re

from . import tools

MORE = dict(RULES=("rules", str, "a text"), ACTIONS=("actions", dict, "a dictionary"), BEFORE=("before", list, "a list of actions"), EVENTS=("events", list, "a list"), CAN=("can", list, "a list"), SETTINGS=("settings", dict, "a dictionary"), PASSES=("passes", str, "a text"), USE=("use", bool, "True or False"))
SAYS = ("NAME", "BRIEF", "ROUNDS", "ENDS", "POLL", "MEASURES", *MORE)
HERE = pathlib.Path(__file__).parent / "addons"         # those that come along. A file names one by its name alone: "addons": ["land"]
PARTS = ("brief", "tools", "poll", "measures")


def unknown(text):
    """(name, line) of a word in a program that stands for nothing, such as retrun, or None. It would only show when the program gets there, and then in every run."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return None
    every = list(ast.walk(tree)); used = [x for x in every if isinstance(x, ast.Name)]
    if any(isinstance(x, ast.ImportFrom) and x.names[0].name == "*" for x in every) or {"exec", "eval", "globals", "vars", "setattr"} & {x.id for x in used}:
        return None                                     # it can make names that nobody sees from outside
    have = {x.id for x in used if not isinstance(x.ctx, ast.Load)} | set(dir(builtins)) | {"__file__", "__annotations__"}
    for x in every:
        have |= {x.name} if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) else {x.arg} if isinstance(x, ast.arg) else {(a.asname or a.name).split(".")[0] for a in x.names} if isinstance(x, (ast.Import, ast.ImportFrom)) else {x.rest} if isinstance(x, ast.MatchMapping) else {x.name} if type(x).__name__ in ("TypeVar", "ParamSpec", "TypeVarTuple") else set()
    guarded = {id(y) for t in every if isinstance(t, ast.Try) and any(h.type is None or "Error" in ast.dump(h.type) or "Exception" in ast.dump(h.type) for h in t.handlers) for b in t.body for y in ast.walk(b)}
    return next(((x.id, x.lineno) for x in sorted(used, key=lambda x: x.lineno) if x.id not in have and id(x) not in guarded), None)


def counted(tree):
    """The names of the numbers that measure() gives, as they stand in the dictionaries it returns. So a form can offer them before anything ran."""
    f = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == "measure")
    return list(dict.fromkeys(k.value for r in ast.walk(f) if isinstance(r, ast.Return) for d in ast.walk(r) if isinstance(d, ast.Dict) for k in d.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)))


def read(text, name=None):
    """{name, brief, tools, poll, measures} from the text of an add-on, with only what it has, or ValueError in words. name: that of the file, where NAME is missing."""
    if not isinstance(text, str) or len(text) > tools.CODE:
        raise ValueError(f"an add-on is a Python file of up to {tools.CODE:,} characters")
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, MemoryError, RecursionError) as e:
        raise ValueError("the add-on is not valid Python" + (f": {e.msg} in line {e.lineno}" if isinstance(e, SyntaxError) else "")) from None
    if odd := unknown(text):
        raise ValueError(f"line {odd[1]}: {odd[0]} is not defined")
    has = {}
    for x in tree.body:
        if isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name) and x.targets[0].id in SAYS:
            try:
                has[x.targets[0].id] = ast.literal_eval(x.value)
            except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                raise ValueError(f"{x.targets[0].id} in an add-on is a plain value, not something that is worked out") from None
    for k, kind, says in (("NAME", str, "a text"), ("BRIEF", str, "a text"), ("ROUNDS", bool, "True or False"), ("ENDS", bool, "True or False"), ("POLL", dict, "a question with its answers"), ("MEASURES", dict, "a SELECT for each name"), *((k, x[1], x[2]) for k, x in MORE.items())):
        if k in has and type(has[k]) is not kind:
            raise ValueError(f"{k} in an add-on is {says}")
    called = has.get("NAME") or re.sub(r"[^a-z0-9_]+", "_", (name or "").lower()).strip("_")
    out = {"name": called, **({"brief": has["BRIEF"].strip()} if has.get("BRIEF", "").strip() else {}), **({"poll": has["POLL"]} if has.get("POLL") else {}), **({"measures": has["MEASURES"]} if has.get("MEASURES") else {})}
    has_ = {x.name for x in tree.body if isinstance(x, ast.FunctionDef)}
    if "run" in has_:
        note = " ".join((ast.get_docstring(tree) or "").split())
        if not note:
            raise ValueError("an add-on with a program begins with what agents are told about it, in three quotes")
        out["tools"] = [dict(name=called, note=note, code=text, **({"rounds": True} if has.get("ROUNDS") else {}), **({"ends": True} if has.get("ENDS") else {}), **{x[0]: has[k] for k, x in MORE.items() if k in has},
                             **({"draws": True} if "draw" in has_ else {}), **({"counts": counted(tree)} if "measure" in has_ else {}))]
    if not set(out) - {"name"}:
        raise ValueError("this file adds nothing: an add-on has a function run(input, state, info), or BRIEF, POLL or MEASURES")
    tools.check(dict(brief=out.get("brief", ""), tools=copy.deepcopy(out.get("tools", [])), poll=out.get("poll"), features={"map": True, "credits": True}))
    return out


def joined(base, xs):
    """The settings of a run with these add-ons besides what it has. Two that want the same thing are refused, never mixed in silence."""
    out = dict(base)
    for x in xs:
        if x.get("brief"):
            out["brief"] = "\n\n".join(filter(None, [(out.get("brief") or "").strip(), x["brief"]]))
        if x.get("poll"):
            if out.get("poll"):
                raise ValueError("two parts of this experiment put a question to every agent, and there is room for one")
            out["poll"] = x["poll"]
        for t in x.get("tools", []):
            if any(isinstance(y, dict) and y.get("name") == t["name"] for y in out.get("tools") or []):
                raise ValueError(f"there are two tools with the name {t['name']}")
            out["tools"] = [*(out.get("tools") or []), t]
    return out


def text(tool, brief="", poll=None):
    """A tool of a run as a file that others can load. One that came from such a file is that file."""
    code = tool["code"]
    try:
        if read(code, tool["name"]).get("tools") == [{k: tool[k] for k in ("name", "note", "code", "rounds", "ends", "use", *tools.MORE) if k in tool}]:
            return code
    except ValueError:
        pass
    note = tool["note"].replace("\\", "\\\\").replace('"""', '\\"\\"\\"').strip(); note += " " * note.endswith('"')
    return "\n".join([f'"""{note}"""', f"NAME = {tool['name']!r}", *["ROUNDS = True"] * bool(tool.get("rounds")), *["ENDS = True"] * bool(tool.get("ends")), *[f"{k} = {tool[x[0]]!r}" for k, x in MORE.items() if x[0] in tool], *([f"BRIEF = {brief!r}"] if brief else []), *([f"POLL = {poll!r}"] if poll else []), "", code])


def opened(names, folder):
    """The add-ons that a file names. Their addresses count from the folder of the file."""
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError('addons is a list of Python files, such as ["island.py"], or of names of those that come along: ' + ", ".join(sorted(x.stem for x in HERE.glob("*.py"))))
    xs = []
    for n in names:
        f = pathlib.Path(folder) / n if n.endswith(".py") else HERE / f"{pathlib.Path(n).name}.py"
        try:
            xs.append(read(f.read_text(), f.stem))
        except (OSError, UnicodeDecodeError):
            raise ValueError(f"there is no add-on {f}") from None
        except ValueError as e:
            raise ValueError(f"{n}: {e}") from None
    return xs


def into(spec, folder="."):
    """An experiment file, or the settings of one run, with its add-ons put in, so that what is run, sent and repeated holds all of it. A variant can have add-ons of its own: they take the place of those that all runs have."""
    if isinstance(spec, dict) and isinstance(b := spec.get("base"), dict) and "addons" in b and "addons" not in spec:       # beside the other settings of the runs, or at the top: both mean the same
        spec = {**spec, "base": {k: v for k, v in b.items() if k != "addons"}, "addons": b["addons"]}
    if not isinstance(spec, dict):
        return spec
    own = {a: c["addons"] for a, c in (spec.get("arms") if isinstance(spec.get("arms"), dict) else {}).items() if isinstance(c, dict) and "addons" in c}
    if spec.get("addons") is None and not own:
        return spec
    xs, out = opened(spec.get("addons") or [], folder), {k: v for k, v in spec.items() if k != "addons"}
    if not {"arms", "base"} & set(out):
        if any("measures" in x for x in xs):
            raise ValueError("measures belong to an experiment, not to a single run")
        return joined(out, xs)
    if not isinstance(out.get("base"), dict):
        raise ValueError("add-ons go with agents together")
    base, more = out["base"], {}; out["base"] = joined(base, xs); every = list(xs)
    for a, names in own.items():
        its = opened(names or [], folder); every += [x for x in its if x["name"] not in {y["name"] for y in every}]
        c = {k: v for k, v in out["arms"][a].items() if k != "addons"}; whole = joined({**base, **c}, its); was = joined({**base, **c}, xs)
        more[a] = {**c, **{k: whole.get(k, [] if k == "tools" else None if k == "poll" else "") for k in ("tools", "brief", "poll") if whole.get(k) != was.get(k)}}
    if own:
        out["arms"] = {a: more.get(a, c) for a, c in out["arms"].items()}
    measures = {}
    for x in every:
        if both := set(measures) & set(x.get("measures", {})):
            raise ValueError(f"two add-ons have a measure “{min(both)}”")
        measures.update(x.get("measures", {}))
    if measures:
        out["measures"] = {**measures, **(out.get("measures") or {})}
    return out


GONE = dict(land=("land", "buy_cell", ("most",)), steps=("extra_steps", "buy_step", ("most", "actions", "submits")), fade=("fading_blocks", None, ("rounds",)))


def revived(c):
    """The settings of a run from before 29 December 2026 that had land, extra steps or fading blocks, with the add-ons that do the same now. Its log stays as it is."""
    f = c.get("features") if isinstance(c, dict) and isinstance(c.get("features"), dict) else {}
    had = [k for k in GONE if f.get(k) is True]
    if not had:
        return c
    c = copy.deepcopy(c); cost = (c.get("economy") or {}).get("cost") or {}
    for k in had:
        file, action, numbers = GONE[k]; t = read((HERE / f"{file}.py").read_text(), file)["tools"][0]
        t["settings"] = {**t["settings"], **{x: v for x, v in (c.get(k) or {}).items() if x in numbers}}
        if action in cost:
            t["actions"][action]["price"] = cost[action]
        c["tools"] = [*(c.get("tools") or []), t]
    for k in GONE:
        c["features"].pop(k, None); c.pop(k, None); cost.pop(GONE[k][1], None)
    return c
