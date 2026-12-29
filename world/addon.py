"""An add-on: one Python file that adds something of a researcher's own to a run, such as a map, a market or a rule. Whoever has the file can use it in an
experiment file ("addons": ["island.py"]) or load it into a form of the site, and gets the same.

The file is a tool (tools.py): what stands first in it, in quotes, is what agents read about it, and `run(input, state, info)` is its program. Constants with a plain
value say the rest: NAME, BRIEF (instructions for every agent), ROUNDS (it also runs when each round begins), ENDS (it can end the run), POLL, MEASURES.
A file is only read here, never run: its program runs in the sandbox like any other tool. With no `run` it brings only instructions, a question or measures."""
import ast, pathlib, re

from . import tools

SAYS = ("NAME", "BRIEF", "ROUNDS", "ENDS", "POLL", "MEASURES")
PARTS = ("brief", "tools", "poll", "measures")


def read(text, name=None):
    """{name, brief, tools, poll, measures} from the text of an add-on, with only what it has, or ValueError in words. name: that of the file, where NAME is missing."""
    if not isinstance(text, str) or len(text) > tools.CODE:
        raise ValueError(f"an add-on is a Python file of up to {tools.CODE:,} characters")
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, MemoryError, RecursionError) as e:
        raise ValueError("the add-on is not valid Python" + (f": {e.msg} in line {e.lineno}" if isinstance(e, SyntaxError) else "")) from None
    has = {}
    for x in tree.body:
        if isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name) and x.targets[0].id in SAYS:
            try:
                has[x.targets[0].id] = ast.literal_eval(x.value)
            except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                raise ValueError(f"{x.targets[0].id} in an add-on is a plain value, not something that is worked out") from None
    for k, kind, says in (("NAME", str, "a text"), ("BRIEF", str, "a text"), ("ROUNDS", bool, "True or False"), ("ENDS", bool, "True or False"), ("POLL", dict, "a question with its answers"), ("MEASURES", dict, "a SELECT for each name")):
        if k in has and type(has[k]) is not kind:
            raise ValueError(f"{k} in an add-on is {says}")
    called = has.get("NAME") or re.sub(r"[^a-z0-9_]+", "_", (name or "").lower()).strip("_")
    out = {"name": called, **({"brief": has["BRIEF"].strip()} if has.get("BRIEF", "").strip() else {}), **({"poll": has["POLL"]} if has.get("POLL") else {}), **({"measures": has["MEASURES"]} if has.get("MEASURES") else {})}
    if any(isinstance(x, ast.FunctionDef) and x.name == "run" for x in tree.body):
        note = " ".join((ast.get_docstring(tree) or "").split())
        if not note:
            raise ValueError("an add-on with a program begins with what agents are told about it, in three quotes")
        out["tools"] = [dict(name=called, note=note, code=text, **({"rounds": True} if has.get("ROUNDS") else {}), **({"ends": True} if has.get("ENDS") else {}))]
    if not set(out) - {"name"}:
        raise ValueError("this file adds nothing: an add-on has a function run(input, state, info), or BRIEF, POLL or MEASURES")
    tools.check(dict(brief=out.get("brief", ""), tools=out.get("tools", []), poll=out.get("poll"), features={}))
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
        if read(code, tool["name"]).get("tools") == [{k: tool[k] for k in ("name", "note", "code", "rounds", "ends") if k in tool}]:
            return code
    except ValueError:
        pass
    note = tool["note"].replace("\\", "\\\\").replace('"""', '\\"\\"\\"').strip(); note += " " * note.endswith('"')
    return "\n".join([f'"""{note}"""', f"NAME = {tool['name']!r}", *["ROUNDS = True"] * bool(tool.get("rounds")), *["ENDS = True"] * bool(tool.get("ends")), *([f"BRIEF = {brief!r}"] if brief else []), *([f"POLL = {poll!r}"] if poll else []), "", code])


def opened(names, folder):
    """The add-ons that a file names. Their addresses count from the folder of the file."""
    if not isinstance(names, list) or not all(isinstance(n, str) and n.endswith(".py") for n in names):
        raise ValueError('addons is a list of Python files, such as ["island.py"]')
    xs = []
    for n in names:
        f = pathlib.Path(folder) / n
        try:
            xs.append(read(f.read_text(), f.stem))
        except (OSError, UnicodeDecodeError):
            raise ValueError(f"there is no add-on {f}") from None
        except ValueError as e:
            raise ValueError(f"{n}: {e}") from None
    return xs


def into(spec, folder="."):
    """An experiment file, or the settings of one run, with its add-ons put in, so that what is run, sent and repeated holds all of it."""
    if not isinstance(spec, dict) or spec.get("addons") is None:
        return spec
    xs, out = opened(spec["addons"], folder), {k: v for k, v in spec.items() if k != "addons"}
    if not {"arms", "base"} & set(out):
        if any("measures" in x for x in xs):
            raise ValueError("measures belong to an experiment, not to a single run")
        return joined(out, xs)
    if not isinstance(out.get("base"), dict):
        raise ValueError("add-ons go with agents together, in a file that has base")
    out["base"] = joined(out["base"], xs); own = {}
    for x in xs:
        if both := set(own) & set(x.get("measures", {})):
            raise ValueError(f"two add-ons have a measure “{min(both)}”")
        own.update(x.get("measures", {}))
    if own:
        out["measures"] = {**own, **(out.get("measures") or {})}
    return out
