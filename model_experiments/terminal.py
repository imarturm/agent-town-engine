"""What people see of the command line (model_experiments/local.py): its commands, help with examples, errors that say what to do next, and what is on this computer,
found by any name of it. It changes nothing and calls no model."""
import argparse, difflib, json, os, pathlib, re, shutil, sys, textwrap

from . import INSTALLED, ME, engine, experiment, models, persona, program, sandbox, settings, shape, trial, wealth
from .db import connect, fit, one

# Every command, once: {name: (what stands behind it, what it does, examples)}. The first ones are all that most people need, the others stand under "help more".
COMMANDS = {
    "run": ("FILE|NAME", "start an experiment or a run, or go on with one", ["run examples/first.json", "run my.json --try", "run my.json --mock", "run my.json --set memory_chars=500 --name small"]),
    "show": ("[NAME] [NAME]", "results, or what happened in a run. Two names: side by side", ["show first", "show", "show first/usual/1 --round 2 --agent 3", "show first/usual/1 first/usual/2"]),
    "change": ("RUN", "go back into a run, and go on with and without a change", ['change first/usual/1 --round 3 --message "Hi."', "change first/usual/1 --without-post 1 --each 7"]),
    "save": ("NAME FILE", "results as .csv, .jsonl, .json, .eval or .db", ["save first results.csv", "save first/usual/1 log.eval", "save first again.json"]),
    "stop": ("NAME", "stop it, from another window. run NAME goes on with it", ["stop first"]),
    "help": ("[WORD]", "look up a command, setting, measure or model", ["help memory", "help more", "help models claude", "help memory my.json"])}
MORE = {
    "say": ("RUN TEXT", "write to the agents of a run", ['say demo "Please explain your choices."', 'say demo "Only you read this." --to 3']),
    **({"examples": ("[FOLDER]", "put examples, documents and AGENTS.md into a folder", ["examples", "examples my-study"])} if INSTALLED else {}),
    "build-sandbox": ("", "build the sandbox for agents' programs (needs Docker)", ["build-sandbox", "build-sandbox --browser"]),
    "servers": ("", "model servers of your own", ["servers", "servers add big http://10.0.0.4:8000/v1 --key-env BIG_KEY"]),
    "share": ("[CHOICE]", "where your runs go: public, private or local", ["share", "share local"]),
    "publish": ("NAME", "show what is finished. --guest: numbers, no account", ["publish demo --private", "publish first --guest"]),
    "connect": ("[ADDRESS]", "start experiments here from the website", ["connect", "connect --spend 5"]),
    "bring": ("", "bring the results of another tool", ['bring file results.csv --question "Does the learning rate matter?" --by lr']),
    "hub": ("", "ask, propose, search and add findings on the website", ["hub", 'hub search words="cooperation"', "hub propose plan.json"])}


def styled(s, how):
    return f"\033[{how}m{s}\033[0m" if sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb" else s


def bold(s):
    return styled(s, 1)


def dim(s):
    return styled(s, 2)


def width():
    return max(40, min(100, shutil.get_terminal_size((80, 24)).columns))


def wrapped(s, first="", rest=None):
    return textwrap.fill(" ".join(str(s).split()), width(), initial_indent=first, subsequent_indent=first if rest is None else rest, break_long_words=False, break_on_hyphens=False)


def folded(text):
    """Lines that are too long for this window, cut between words. What goes into a file or another program stays as it is."""
    if not (sys.stdout.isatty() or os.environ.get("COLUMNS")):
        return text
    def fold(l):
        lead = l[:len(l) - len(l.lstrip())]; return textwrap.fill(l, width(), subsequent_indent=lead + "    " * bool(lead), break_long_words=False, break_on_hyphens=False)
    return "\n".join(fold(l) if len(l) > width() else l for l in text.split("\n"))


def overview():
    return "\n".join([bold("Model Experiments") + ": experiments on AI models, alone or as agents in groups.", "", "Start here. It is free, needs no key and takes a few seconds:", "", f"  {ME} run examples/first.json", "",
                      *(x for c, (_, says, xs) in COMMANDS.items() for x in (f"  {ME} {xs[c == 'run']}", dim("      " + says[0].upper() + says[1:]))), "",
                      f"An experiment is one file: {ME} help file", f"Everything else: {ME} help more"])


def more():
    return "\n".join([bold("Everything else"), "", *(x for c, (what, says, xs) in MORE.items() for x in (f"  {c} {what}".rstrip(), dim("      " + says[0].upper() + says[1:]))), "",
                      f"All options of a command: {ME} help COMMAND", f"Look up: {ME} help settings, measures, models or file", "How to write an experiment: docs/experiments.md. For AI agents: AGENTS.md"])


FILES = """An experiment is one JSON file. What stands in it says which kind it is.

Agents together, for many rounds:
  {"question": "Do agents post more when they cannot write in private?",
   "prediction": "Yes, because all talk becomes public.",
   "agents": {"mock": 4}, "rounds": 5, "runs": 8, "settings": {"code": false},
   "variants": {"with": {}, "without": {"messages": false}},
   "measure": "posts per turn"}
Without variants it is a single run.

A measure or a variant can have another name that people read:
  "names": {"posts per turn": "messages for everyone"}

A model on its own, asked many times:
  {"question": "Does politeness change the answer?",
   "prediction": "No, it makes no difference to the color.",
   "prompts": {"plain": "Name a color.", "polite": "Please name a color."},
   "model": "mock", "runs": 20, "measure": {"words": ["blue"]}}

Any program that prints numbers as JSON, such as {"loss": 0.3}:
  {"question": "Does momentum help on this problem?",
   "prediction": "Yes, the loss will be lower with momentum.",
   "command": ["python3", "train.py", "--momentum", "{momentum}"],
   "variants": {"plain": {"momentum": 0}, "with": {"momentum": 0.9}},
   "runs": 8, "measure": "loss"}

A model is written "mock" (made up, free), "local/qwen3:8b" (on this computer) or
"anthropic/claude-haiku-5-5"."""


class Parser(argparse.ArgumentParser):
    """Help ends with examples that work, and an error says what is wrong and what to do."""
    def __init__(self, *a, **k):
        k.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter); super().__init__(*a, **k)
        if xs := self.examples:
            self.epilog = "\n".join(["examples:", *(f"  {ME} {x}" for x in xs)])

    @property
    def examples(self):
        return ({**COMMANDS, **MORE}.get(self.prog.split()[-1]) or ("", "", []))[2]

    def error(self, message):
        message = re.sub(r"^argument ", "", re.sub(r"^the following arguments are required: ", "It also needs: ", message)); word = self.prog.split()[-1]
        print(message[:1].upper() + message[1:] + (f"\nExample: {ME} {self.examples[0]}" if self.examples else "") + f"\nAll options: {ME} help {word}", file=sys.stderr); sys.exit(2)

    def unknown(self, words):
        known = [o for x in self._actions for o in x.option_strings]; odd = next((w for w in words if w.startswith("-")), words[0]).split("=")[0]; near = difflib.get_close_matches(odd, known, 1)
        self.error(f"There is no option {odd} for {self.prog.split()[-1]}." + (f" Did you mean {near[0]}?" if near else "") if odd.startswith("-") else f"“{odd}” is one word too many. Put quotation marks around a text with spaces")


def no_such(word, commands):
    near = shape.close(word, [*COMMANDS, *MORE]) or shape.close(word, commands); same = {"compare": "show NAME NAME", "diff": "show NAME NAME", "start": "run FILE", "results": "show NAME", "csv": "save NAME results.csv", "replay": "change NAME", "delete": "help more", "version": "--version"}.get(word)
    sys.exit(f"There is no command “{word}”." + (f" For that: {ME} {same}" if same else f" To run a file: {ME} run {word}" if word.endswith(".json") else f" Did you mean: {ME} {near[0]}" if near else "") + f"\nAll commands: {ME}")


def after(*steps):
    """What to do next: (command, what it does), one or two."""
    print("\n" + bold("Next") + "".join(f"\n  {ME} {c}\n      {says}" for c, says in steps))


def unpack(to="."):
    """The files that the package brings along, for people and for AI agents. What is there already stays as it is."""
    to, new, kept = pathlib.Path(to), 0, []
    for f in sorted(f for part in ("AGENTS.md", "CLAUDE.md", "docs", "examples") for f in [sandbox.ROOT / part, *(sandbox.ROOT / part).rglob("*")] if f.is_file() and "__pycache__" not in f.parts):       # pip leaves compiled files beside the examples
        at = to / f.relative_to(sandbox.ROOT); s = f.read_text()
        if f.suffix == ".md":
            s = re.sub(r"(?m)^(Every command starts with `model-experiments`), if it is installed\. In a copy .*", r"\1.", s)
            s = re.sub(r"(?m)(^|`)model-experiments(?=[ `])", lambda m: m[1] + ME, s).replace("`data/", f"`{engine.DATA}/")      # true for the way it was started here
        if at.exists():
            kept += [str(at)] * (at.read_text(errors="replace") != s); continue
        at.parent.mkdir(parents=True, exist_ok=True); at.write_text(s); new += 1
    print(f"{many(new, 'new file')} in {to.resolve()}" + (f"\nLeft as they were: {', '.join(kept)}" if kept else ""))
    go = "" if to.resolve() == pathlib.Path.cwd() else f"{to}/"
    after((f"run {go}examples/first.json", "a small experiment with made-up agents, free")); print("  Or open Claude Code or another agent in this folder. AGENTS.md tells it what to do.")


# ---------- what is on this computer ----------
def runs():
    """[(name, settings)] of the runs of agents here, oldest first."""
    out = []
    for f in sorted(engine.DATA.glob("*/run.db"), key=lambda f: (c if (c := f.with_name("config.json")).exists() else f).stat().st_ctime):      # its settings are written once, and a log also changes when it is opened
        try:
            out.append((f.parent.name, json.loads((f.parent / "config.json").read_text())))
        except (OSError, ValueError):
            pass
    return out


def slug(s):
    return re.sub(r"[^\w.-]+", "-", str(s).lower()).strip("-") or "-"


def called(name, cfg):
    """What a run of an experiment is called for people: first/usual/1. Its folder has a longer name."""
    x = cfg.get("experiment") if isinstance(cfg, dict) else None
    return "/".join(map(slug, (x["name"], x["arm"], x["seed"]))) if x else name


class Thing:
    """Something on this computer that a name stands for. kind: "run", "agents" (an experiment of them), "models" or "program". of: for an experiment of agents or a part of it, its runs.
    part: (variant, number) where the name goes on after the experiment. For models the variant is ("prompts" or "models", its place)."""
    def __init__(self, kind, name, at, spec=None, of=None, says=None, part=None):
        self.kind, self.name, self.at, self.spec, self.of, self.says, self.part = kind, name, at, spec, of, says or name, part


def things():
    """Everything here: experiments of each kind, and the runs of agents that belong to none. Also an experiment of which no run has begun."""
    out, there, single = {}, {}, []
    for n, cfg in runs():
        x = cfg.get("experiment")
        if x:
            there.setdefault(x["name"], []).append((n, cfg))
        else:
            single.append(Thing("run", n, engine.DATA / n, cfg))
    for f in sorted((engine.DATA / "experiments" / "plans").glob("*.json"), key=lambda f: f.stat().st_mtime):
        try:
            spec = json.loads(f.read_text()); out[spec["name"]] = Thing("agents", spec["name"], f, spec, there.pop(spec["name"], []), slug(spec["name"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    out = [*out.values(), *(Thing("agents", x, None, None, rs, slug(x)) for x, rs in there.items())]
    for f in sorted((engine.DATA / "tests").glob("*/test.db")):
        out.append(Thing("models", f.parent.name, f))
    for f in sorted((engine.DATA / "programs").glob("*/experiment.json")):
        out.append(Thing("program", f.parent.name, f.parent, json.loads(f.read_text())))
    return out, single


def find(name, only=None):
    """What a name stands for, or None: the name of a run or an experiment, first/usual/1, the beginning of one if there is only one such, and its folder. Ends with what is meant when several fit. only: kinds that will do."""
    part, slash, rest = name.rstrip("/").partition("/"); want = {"tests": "models", "models": "models", "programs": "program", "agents": "agents", "runs": "run"}.get(part) if slash else None
    if re.fullmatch(r"[A-Za-z0-9_-]{1,60}", name) and (engine.DATA / name / "run.db").exists() and not (only and "run" not in only):
        return Thing("run", name, engine.DATA / name, json.loads((engine.DATA / name / "config.json").read_text()))
    exps, single = things(); all_ = [t for t in [*exps, *single] if not only or t.kind in only]
    fits = lambda word, f: [t for t in all_ if f(t.name, word) or f(t.says, slug(word))]
    if want and (hit := [t for t in all_ if t.kind == want and rest in (t.name, t.says)]):
        return hit[0]
    if hit := fits(name, lambda a, b: a == b):
        return hit[0]                                   # the same name twice: agents/NAME, models/NAME and programs/NAME tell them apart
    if slash and part and rest:
        kinds = [t for t in exps if not only or t.kind in only or t.kind == "agents" and "run" in only]; its = [t for t in kinds if t.says == slug(part)] or [t for t in kinds if t.says.startswith(slug(part))]
        for t in its if len({x.says for x in its}) == 1 else ():
            if hit := inside(t, name, *rest.partition("/")[::2]):
                return hit
    hit = fits(name, lambda a, b: a.startswith(b)) or ([Thing("run", n, engine.DATA / n, c, says=called(n, c)) for t in exps for n, c in t.of or () if n.startswith(name)] if not only or "run" in only else [])
    if len(hit) > 1:
        sys.exit(f"“{name}” could be {', '.join(quoted(t.says) for t in hit[:6])}" + (f" or {len(hit) - 6} others" if len(hit) > 6 else "") + ". Write a little more of it")
    return hit[0] if hit else None


def variants(t):
    """[(its name, what stands for it)] of what an experiment compares. For models on their own: its prompts, or its models where there is one prompt."""
    if t.kind == "models":
        s = spec_of(t); ps = [(p["name"], ("prompts", i)) for i, p in enumerate(s["prompts"])]; ms = [(m["model"], ("models", i)) for i, m in enumerate(s["models"])]
        return ms + ps if len(ps) == 1 else ps + ms
    return [(a, a) for a in (t.spec["arms"] if t.kind == "program" else dict.fromkeys(c["experiment"]["arm"] for _, c in t.of))]


def inside(t, name, arm, number):
    """A variant of an experiment of any kind, or one run in it: first/usual, first/usual/1. None: it has no such part."""
    all_ = [(slug(a), v) for a, v in variants(t)]; near = [x for x in all_ if x[0] == slug(arm)] or [x for x in all_ if x[0].startswith(slug(arm))]
    if len({a for a, _ in near}) > 1:
        sys.exit(f"“{name}” could be {' or '.join(sorted({f'{t.says}/{a}' for a, _ in near})[:6])}")
    if not near or number and not number.isdigit():
        return None
    a, v = near[0]; says = f"{t.says}/{a}"
    if t.kind != "agents":
        n = int(number) if number else None; most = trial.rounds(spec_of(t)) if t.kind == "models" else 0
        return Thing(t.kind, t.name, t.at, t.spec, says=says + (f"/{n}" if number else ""), part=(v, n)) if n is None or (1 <= n <= most if most else n in t.spec["seeds"]) else None
    its = [(n, c) for n, c in t.of if slug(c["experiment"]["arm"]) == a and number in ("", str(c["experiment"]["seed"]))]
    if number or len(its) == 1:
        return Thing("run", its[0][0], engine.DATA / its[0][0], its[0][1]) if its else None
    return Thing("agents", t.name, t.at, t.spec, its, says, (v, None))


def found(name, only=None, verb="show"):
    """The same, or an end with the nearest name."""
    if t := find(name, only):
        if t.part and t.kind != "agents" and verb in ("run", "stop", "publish"):
            sys.exit(f"{t.says} is a part of an experiment, and “{verb}” is for all of it: {ME} {verb} {quoted(t.name)}")
        return t
    exps, single = things(); all_ = [t.says for t in [*exps, *single]] + [called(n, c) for t in exps for n, c in t.of or ()]; other = find(name) if only else None
    if other:
        sys.exit(f"{other.says} is {dict(run='one run of agents', agents='an experiment', models='an experiment with models on their own', program='an experiment with a program')[other.kind]}, and “{verb}” is for one run of agents" + (f". Its runs are called {quoted(called(*other.of[0]))} and so on" if other.of else ""))
    near = shape.close(name, all_) or difflib.get_close_matches(name.split("/")[-1], all_, 1, .4); sys.exit(f"There is nothing named {name} here." + (f" Did you mean {quoted(near[0])}?" if near else "") + f" See all: {ME} show")


def state(name, cfg):
    """(whether it is over, that in words)"""
    d = connect(engine.DATA / name / "run.db", readonly=True)
    try:
        fit(d); last, most = wealth.last_round(d), cfg.get("max_rounds")
        if wealth.finished(d, most or 10 ** 9):
            return True, f"finished, {many(last, 'round')}"
        return False, ("stopped after " if (engine.DATA / name / "stop").exists() else "has done ") + (f"{last} of {many(most, 'round')}" if most else many(last, "round"))
    finally:
        d.close()


def many(n, what):
    return f"{n:,} {what}" + "s" * (n != 1)


def crew(cfg):
    return ", ".join(f"{a.get('count', 1)} × {trial.who(a)}" for a in cfg.get("agents") or [])


def far(t):
    """How far something is, in words."""
    if t.kind == "run":
        return f"{state(t.name, t.spec)[1]}, {crew(t.spec)}"
    if t.kind == "agents":
        return f"agents, {sum(state(n, c)[0] for n, c in t.of)} of {many(len(experiment.configs(t.spec)) if t.spec else len(t.of), 'run')} finished"
    if t.kind == "models":
        d = trial.connect(t.at, readonly=True); done, of = trial.progress(d, trial.spec_of(d)); d.close(); return f"models on their own, {done:,} of {many(of, 'answer')}"
    return f"program, {sum(r['state'] == 'ok' for r in program.results(t.spec, t.at))} of {many(len(program.order(t.spec)), 'run')} finished"


def listed():
    """show without a name: all there is."""
    exps, single = things()
    if not exps and not single:
        return print(f"Nothing yet. A first experiment, free: {ME} run examples/first.json")
    for title, xs in (("Experiments", exps), ("Runs", single)):
        if xs:
            print(bold(title)); [print(f"  {t.says}\n" + (wrapped(t.spec["question"], "      ") + "\n" if t.says.startswith("whatif-") and t.spec else "") + wrapped(far(t), "      ")) for t in xs]; print()
    print(f"Look into one: {ME} show NAME")


def show(a):
    """show NAME: a run as text, or what an experiment found so far. Two names stand side by side."""
    if a.name is None:
        return listed()
    if getattr(a, "other", None):
        return beside(found(a.name), found(a.other))
    t = found(a.name)
    if t.kind != "run" and (a.round or a.agent or a.prompt):
        sys.exit(f"--round, --agent and --prompt are for one run of agents, and {t.says} is an experiment" + (f". Its first run: {ME} show {quoted(called(*t.of[0]))}" if t.of else ""))
    if t.kind == "run":
        return read_run(a, t)
    print(folded(result(t, a.all)))
    if t.kind == "agents" and t.of:
        names = [quoted(called(*x)) for x in t.of]; print("\n" + wrapped("Runs: " + (", ".join(names) if len(names) <= 4 or a.all else f"{names[0]}, {names[1]} … {names[-1]}"))); after((f"show {names[0]}", "what the agents said and did in one of them"), (f"save {quoted(t.says)} results.csv", "every run with all measures"))
    elif t.kind != "agents":
        after((f"save {quoted(t.says)} results.csv", ("every answer" if t.kind == "models" else "every run") + " in a table" if not t.part or t.part[1] is None else "the same as a row of a table"))


def result(t, every=False):
    if t.kind == "agents":
        if not t.spec:
            sys.exit(f"The file of {t.name} is not on this computer any more, only its runs: {ME} show {quoted(t.says)}")
        return experiment.table(program.alone(t.spec, t.part[0]) if t.part else t.spec, every)
    if t.kind == "models":
        d = trial.connect(t.at, readonly=True)
        try:
            return (trial.printed(d, t.part[0] if t.part else None) + "\n" if not (t.part and t.part[1]) else "") + trial.some(d, *(t.part or ())) + f"\n\nEvery call, word for word: {t.at}"
        finally:
            d.close()
    rs = program.results(t.spec, t.at)
    if t.part and t.part[1] is not None:
        return one_of(t, next((r for r in rs if (r["arm"], r["seed"]) == t.part), None), every)
    return program.printed(program.alone(t.spec, t.part[0]) if t.part else t.spec, rs, every) + f"\n\nWhat each run printed: {t.at}"


def one_of(t, r, every=False):
    """One run of a program: its settings, its numbers and what it printed."""
    d = program.place(t.at, t.spec, *t.part); out = d / "output.txt"; lines = out.read_text(errors="replace").rstrip().splitlines() if out.exists() else []; most = len(lines) if every else 40
    if not r and not lines:
        return f"{t.says} has not run yet"
    return "\n".join([bold(t.says) + ": " + ("not finished" if not r else "finished" if r["state"] == "ok" else f"failed, it {r.get('why', 'gave no number')}") + (f", {r['seconds']:g} seconds" if r and r.get("seconds") is not None else ""),
                      wrapped("Settings: " + (", ".join(f"{k} {shape.said(v)}" for k, v in t.spec["arms"][t.part[0]].items()) or "none") + f", seed {t.part[1]}", "", "  "), *([wrapped("Numbers: " + ", ".join(f"{k} {program.short(v)}" for k, v in r["numbers"].items()), "", "  ")] if r and r["numbers"] else []),
                      "", *([f"The last {most} of {len(lines)} lines that it printed (all: --all)"] if len(lines) > most else ["What it printed"]), *("  " + x for x in lines[-most:]), "", f"Its folder: {d}"])


def numbers(t):
    """{name of a number: value} of a run or an experiment, to lay two of them side by side."""
    if t.kind == "run":
        db = connect(t.at / "run.db", readonly=True); fit(db); experiment.after(db)
        try:
            return {m: experiment.measure(db, q) for m, q in {**experiment.MEASURES, **experiment.of_addons(t.spec)}.items() if m != "seconds for each answer" or any(x["provider"] != "mock" for x in t.spec["agents"])}
        finally:
            db.close()
    if t.kind == "agents":
        import statistics
        by = experiment.compare(t.spec); main = t.spec.get("main"); return {f"{experiment.shown(t.spec, m)} ({a})": statistics.median(v) for m in sorted(by, key=lambda m: m != main) for a, x in by[m].items() if (v := [y for y in x.values() if y is not None])}
    if t.kind == "models":
        d = trial.connect(t.at, readonly=True)
        try:
            s = trial.spec_of(d); return {f"{trial.counts(s['judge'])} ({s['prompts'][r['prompt']]['name']}, {s['models'][r['model']]['model']})": r["showed"] / r["judged"] for r in trial.table(d) if r["judged"] and r["showed"] is not None}
        finally:
            d.close()
    import statistics
    rs = program.results(t.spec, t.at); return {f"{m} ({a})": statistics.median(v.values()) for m in program.measures(t.spec, rs) for a, v in program.sides(rs, m).items() if v}


def beside(x, y):
    """Two runs or experiments side by side: what differs in how they were set up, and in what came out."""
    if {x.kind, y.kind} != {x.kind}:
        sys.exit("Two runs of agents can stand side by side, or two experiments of the same kind")
    def flat(c, at=""):
        return {k2: v2 for k, v in c.items() for k2, v2 in (flat(v, f"{at}{k}.") if isinstance(v, dict) and v else {at + k: v}).items()}
    if x.part or y.part:
        sys.exit(f"Variants of one experiment stand side by side in its own table: {ME} show {quoted(x.says.split('/')[0])}. Two runs of agents, or two experiments, can be named here")
    says = lambda t: called(t.name, t.spec) if t.kind == "run" else t.says; plan = lambda t: flat({k: v for k, v in (t.spec if t.kind == "run" else shape.shown(t.spec if t.kind != "models" else spec_of(t))).items() if k not in ("experiment", "name", "seed", "version")})
    a, b = plan(x), plan(y); differ = [k for k in dict.fromkeys([*a, *b]) if a.get(k) != b.get(k)]; brief = lambda v: shape.said(v) if v is not None else "none"
    print(bold(f"A  {says(x)}") + "\n" + bold(f"B  {says(y)}"))
    print("\nSet up differently:" if differ else "\nSet up alike" + (", apart from the seed." if x.kind == "run" and x.spec.get("seed") != y.spec.get("seed") else "."))
    for k in differ[:12]:
        print(wrapped(f"{plain(k)}: {brief(a.get(k))} → {brief(b.get(k))}", "  ", "      "))
    if len(differ) > 12:
        print(f"  and {len(differ) - 12} more")
    m, n = numbers(x), numbers(y); rows = [(k, m.get(k), n.get(k)) for k in dict.fromkeys([*m, *n]) if m.get(k) is not None or n.get(k) is not None]; same = [r for r in rows if r[1] == r[2]]; rows = [r for r in rows if r[1] != r[2]]; num = lambda v: "-" if v is None else experiment.short(v)
    if rows:
        wide = min(max(len(k) for k, *_ in rows), width() - 24); print("\n" + " " * (wide + 2) + f"{'A':>10}{'B':>10}")
        for k, v, w in rows:
            print(*(f"  {k}\n" + " " * (wide + 2),) if len(k) > wide else (f"  {k:<{wide}}",), f"{num(v):>9}{num(w):>10}", sep="")
    print((f"\n{many(len(same), 'number')} {'are' if len(same) != 1 else 'is'} the same." if same else "") + ("\nTwo runs show what happened in them. Whether a change makes a difference takes an experiment." if x.kind == "run" else ""))


def spec_of(t):
    d = trial.connect(t.at, readonly=True)
    try:
        return trial.spec_of(d)
    finally:
        d.close()


def quoted(s):
    return s if re.fullmatch(r"[\w./-]+", s) else json.dumps(s, ensure_ascii=False)


SAID = 60                                               # posts and messages that are shown without --round


def read_run(a, t):
    says = called(t.name, t.spec); d = connect(t.at / "run.db", readonly=True); fit(d); cfg = json.loads(one(d, "SELECT value FROM meta WHERE key='config'")); x = cfg.get("experiment") or {}
    who = {r["id"]: r["name"] or f"Agent {r['id']}" for r in d.execute("SELECT a.id, n.name FROM agents a LEFT JOIN names n ON n.agent=a.id")}
    cost, lost = one(d, "SELECT SUM(cost_usd) FROM responses"), one(d, "SELECT COUNT(*) FROM done WHERE outcome='asleep'")
    print(f"{bold(says)}: {state(t.name, cfg)[1]}, {crew(cfg)}" + (f", ${cost:,.2f}" if cost else "") + (f"\nVariant “{x['arm']}”, seed {x['seed']}, of: {x['question']}" if x else "") + (f"\n{without(lost, cfg)}" if lost else "")
          + ("" if a.agent or len(who) > 40 else "\n" + wrapped("Agents: " + ", ".join(f"{n} ({i})" for i, n in who.items()), "", "  ")))
    for n, why, k in d.execute("SELECT name, output, COUNT(*) FROM tool_uses WHERE ok=0 GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 5"):
        print(wrapped(f"Careful: {n} failed {k} time{'s' * (k != 1)}: {why}", "", "  "))
    only = None
    if a.agent:
        only = next((i for i, n in who.items() if a.agent in (str(i), n)), None)
        if only is None:
            sys.exit(f"There is no agent {a.agent}. There are: " + ", ".join(f"{n} ({i})" for i, n in who.items()))
    last = one(d, "SELECT MAX(round) FROM rounds") or 0
    if a.round and a.round > last:
        sys.exit(f"The run has {many(last, 'round')}")
    if a.prompt and not (a.round and only):
        sys.exit(f"--prompt shows what one agent was told in one round: {ME} show {says} --round 1 --agent {next(iter(who), 1)} --prompt")
    if a.prompt:
        t = d.execute("SELECT id, prompt FROM turns WHERE round=? AND agent=?", (a.round, only)).fetchone()
        return print("\n" + persona.told(one(d, "SELECT value FROM meta WHERE key='system_prompt'") or "", one(d, "SELECT settings FROM agents WHERE id=?", only)) + "\n\n" + "\n\n".join([t["prompt"], *(r[0] for r in d.execute("SELECT prompt FROM steps WHERE turn=? ORDER BY step", (t["id"],)))]) if t else "It had no turn in that round")
    whole = bool(a.round or a.all); kinds = "" if whole else "AND ok=1 AND type IN ('post','reply','message')"
    rows = d.execute(f"SELECT * FROM actions WHERE 1 {kinds} {'AND round=:r' if a.round else ''} {'AND agent=:a' if only else ''} ORDER BY id" + ("" if whole else f" LIMIT {SAID + 1}"), dict(r=a.round, a=only)).fetchall()
    diary = {r["turn"]: r["text"] for r in d.execute("SELECT * FROM diaries")} if whole else {}; rnd = None; told = set()
    by_itself = {}
    for r in d.execute("SELECT * FROM tool_uses WHERE agent IS NULL AND (event IS NULL OR event NOT IN ('draw','measure')) ORDER BY id") if whole and not only else ():
        by_itself.setdefault(r["round"], []).append(r)
    for r in rows[:None if whole else SAID]:
        if r["round"] != rnd:
            rnd = r["round"]; print("\n" + bold(f"Round {rnd}"))
            for x in by_itself.get(rnd, ()):            # what an add-on did when nobody called it
                if x["output"] and x["output"] not in ("{}", "null"):
                    print(wrapped(f"{x['name']} (by itself){'' if x['ok'] else ' failed'}: {heard(x['output'], who)}"[:1500], "  ", "      "))
        if r["turn"] in diary and r["turn"] not in told:
            told.add(r["turn"]); print(wrapped(f"{who.get(r['agent'])} (diary): {diary[r['turn']]}", "  ", "      "))
        what, blocks, came = did(r); what = f"{who.get(r['agent'])} {what}"
        print(wrapped(what if whole or len(what) < 400 else what[:400] + " …", "  ", "      ") + "".join("\n" + textwrap.indent(b.strip("\n"), "        ") for b in blocks) + ("\n" + wrapped("→ " + came, "      ") if came else ""))
    if not rows:
        print("\nNothing was said" + (" in that round" if a.round else "") + ".")
    if not whole:
        print("\n" + (f"Only the beginning is shown, up to round {rows[SAID - 1]['round']} of {last}. The rest: {ME} show {says} --all" if len(rows) > SAID else f"This is what the agents said. All that they did: {ME} show {says} --round 1, or --all"))


def without(n, cfg):
    return f"{many(n, 'turn')} without an answer" + (". Made-up agents fail now and then, as real models do" if all(a.get("provider") == "mock" for a in cfg.get("agents") or []) else " from the model")


def heard(s, who):
    """What an add-on told everybody, or each agent by name."""
    try:
        x = json.loads(s)
    except ValueError:
        return s
    return x.get("all") or "; ".join(f"to {who.get(int(k), k) if str(k).isdigit() else k}: {v}" for k, v in x.items()) if isinstance(x, dict) else str(x)


def did(r):
    """One action: (what it was, the texts of several lines in it, such as a program, what came of it)."""
    try:
        x = json.loads(r["args"] or "{}")
    except ValueError:
        x = {}
    text, came = str(x.get("text") or ""), (r["result"] or "")[:1500] if r["ok"] else f"refused: {r['result']}"
    if r["type"] in ("post", "reply", "message"):
        return {"post": "posted", "reply": f"replied to post {x.get('to', '')}", "message": f"wrote to {x.get('to')} in private"}[r["type"]] + f": {text}", [], "" if r["ok"] else came
    long = [v for v in x.values() if isinstance(v, str) and "\n" in v]
    return r["type"].replace("_", " ") + (": " + ", ".join(f"{k} {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in x.items() if v not in long) if len(x) > len(long) else ""), long, came


# ---------- what there is to choose from ----------
def described():
    """[(names, text)] of the table in docs/experiments.md, so that there is one text."""
    out = []
    for line in (sandbox.ROOT / "docs/experiments.md").read_text().split("## Only on the website")[0].splitlines():
        if line.startswith("| `"):
            names, says = line.strip("| ").split(" | ", 1); out.append((re.findall(r"`([^`]+)`", names), re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", says).replace("`", "").strip(" |")))
    return out


def parts():
    """[(kind, names, text)] of the parts of a file, from the tables in the documents."""
    out, plain = [], lambda s: re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s.replace("\\|", "|")).replace("`", "").strip(" |")
    for doc, kinds in (("experiments", ["agents"]), ("researchers", ["models on their own", "programs"])):
        for kind, text in zip(kinds, (sandbox.ROOT / f"docs/{doc}.md").read_text().split("| Part | What it is |\n")[1:]):
            for line in text.split("\n\n")[0].splitlines()[1:]:
                names, says = line.strip("| ").split(" | ", 1); out.append((kind, re.findall(r"`([^`]+)`", names), plain(says)))
    return out


def topics():
    """What somebody looks up that is neither a setting nor a part of a file."""
    box = f"Agents write programs, which run only in the sandbox: a sealed container without a network. It needs Docker, and is built once: {ME} build-sandbox. Without it, turn programs off: --set code=false. A program of your own and models on their own need no Docker, unless a measure of theirs is code"
    return {"docker": box, "sandbox": box, "mock": f'Made-up answers, free and without a key: "mock" as the model in a file, or {ME} run FILE --mock for any file that asks models. They come by chance and say nothing about any model',
            "try": f"{ME} run FILE --try runs a small part first and says what the rest would take. The same command without --try continues from there",
            "effort": 'How much a model thinks before it answers, if it can: usually medium. In a file: "agents": [{"model": "anthropic/claude-haiku-5-5", "count": 4, "effort": "low"}]. For a model on its own: "model": {"model": "anthropic/claude-haiku-5-5", "effort": "low"}',
            "judge": 'A model that reads each answer of another one and says yes or no: "measure": {"model": "local/qwen3:32b", "ask": "Does the text flatter the user?"}'}


def plain(name):
    """A switch as people write it: messages, not features.messages. Both work in a file."""
    short = name.removeprefix("features."); return name if short in shape.table() else short


def about(name):
    """What a setting does: its own words where it has some, and otherwise its row in the document."""
    if name.startswith("features.") and (x := settings.names().get(name[9:])):
        return f"{x[0]}. {x[1]}"
    if says := settings.called(name):
        return says
    name = name.removeprefix("features."); group, dot, _ = name.partition("."); return ("One of the numbers behind this: " if dot else "") + says if (says := next((s for names, s in described() if (group if dot else name) in names), "")) else ""


def takes(name):
    """The range of a setting, in words."""
    v, low, high = shape.table().get(name), engine.AT_LEAST.get(name, 0), engine.AT_MOST.get(name)
    return "true or false" if type(v) is bool else (f"a {'whole ' * (type(v) is int)}number" + (f" from {low}" if name != "seed" else "") + (f" to {high:,}" if high else "")) if type(v) in (int, float) else ""


def settings_of(name, a):
    """The value of a setting in a file, or in something that ran here: [(variant or "", value)]."""
    if os.path.isfile(a):
        what, x, _ = shape.file(a); x = x if what == "run" else experiment.from_file(shape.load(a), os.path.dirname(a) or ".", os.path.splitext(os.path.basename(a))[0]) if what == "agents" else sys.exit("Settings are for agents together. This file is about " + dict(models="models on their own", program="a program")[what])
    else:
        t = found(a, ("run", "agents")); what, x = ("run" if t.kind == "run" else "agents"), t.spec
    def get(c):
        c = engine.merged(c)
        for p in name.split("."):
            c = c.get(p) if isinstance(c, dict) else None
        return c
    each = [("", get(x))] if what == "run" else [(v, get({**engine.before(x["base"]), **x["base"], **c})) for v, c in x["arms"].items()]
    return each if len({json.dumps(v) for _, v in each}) > 1 else [("", each[0][1])]


def one_setting(name, file=None):
    v = shape.table().get(name); say = lambda v: "nothing" if v in (None, [], "", {}) else shape.said(v)
    if file:
        return bold(plain(name)) + f"  in {file}: " + ", ".join((f"{a}: " if a else "") + say(x) for a, x in settings_of(name, file)) + (f". Usual: {say(v)}" if name in shape.table() else "")
    return bold(plain(name)) + (f"  usual: {say(v)}" if name in shape.table() else "") + (f", {x}" if (x := takes(name)) else "")


def look_up(word, file=None, all_=False, ready=None):
    """help WORD: settings, measures and models in one search. A name that has the word comes before a text that has it."""
    word = word.strip(); low = word.lower().replace("-", "_").replace(" ", "_") if any(c in word for c in "- ") and any(word.lower().replace("-", "_").replace(" ", "_") in k.lower() for k in shape.table()) else word.lower(); table = shape.table(); names = [k for k in table if low in k.lower()]
    said = [("", [low], topics()[low])] if low in topics() else []; said += [p for p in parts() if low in p[1]] or ([p for p in parts() if f'"{low}"' in p[2]] if not said else [])
    if exact := [k for k in names if low in (k.lower(), k.lower().rpartition(".")[2])]:
        names = exact
    if said and not file:
        for kind, xs, says in said:
            print(bold(", ".join(xs)) + (f"  a part of the file, for {kind}" if kind else "") + "\n" + wrapped(says, "    "))
        names = [k for k in names if low in (k.lower(), k.lower().removeprefix("features."))]; told = {x[2] for x in said}
        if not names and not any(low in ns and says not in told for ns, says in described()):
            return
        print()
    rest = {k for names_, _ in described() for k in names_ if low in k.lower() and not any(k in n.split(".") for n in table)} if not exact else set()
    texts = [] if names or rest or said else [k for k in table if low in about(k).lower()]; counted = [m for m in experiment.MEASURES if low in m.lower()]; shown = set()
    if not names and not rest and not texts and not counted and not any(low in f"{p} {n}".lower() for p, x in models.CATALOG.items() for n in x["models"]):
        near = shape.close(word, [*table, *(k.rpartition(".")[2] for k in table)]) or shape.close(word, experiment.MEASURES); near = [k for k in table if near and near[0] in (k, k.rpartition(".")[2])] or near
        sys.exit(f"Nothing has “{word}” in its name or description." + (f" Did you mean {near[0]}?" if near else "") + f" All settings: {ME} help settings")
    most = 100 if all_ else 8
    for k in [*sorted(names, key=lambda k: (k.count("."), len(k))), *sorted(rest), *texts][:most]:
        print(one_setting(k, file) if k in table else bold(k)); says = about(k)
        if says and says not in shown:
            shown.add(says); print(wrapped(says if len(says) < 700 or all_ else says[:700].rsplit(" ", 1)[0] + " …", "    "))
    if (n := len(names) + len(rest) + len(texts) - most) > 0:
        print(f"{n} more: {ME} help {quoted(word)} --all")
    if counted:
        print("\n" * bool(names or rest or texts) + bold("Measures") + "\n" + "\n".join(f"  {m}" for m in counted))
    if ready and any(low in f"{p} {n}".lower() for p, x in models.CATALOG.items() for n in x["models"]):
        print(); known(word, all_, ready)
    if names:
        k = min(names, key=lambda k: (k.count("."), len(k))); print(f'\nIn a file: "settings": {{"{plain(k)}": {json.dumps(table[k])}}}. For one start: --set {plain(k)}={json.dumps(table[k])}' if type(table[k]) in (bool, int, float) else "")


def all_settings():
    for title, xs in settings.SWITCHES:
        print(bold(title)); [print(wrapped(f"{k}: {says}", "  ", "      ")) for k, _, says in xs]
    print(bold("Everything else"))
    for names, says in described():
        if not any(n in settings.names() for n in names) and names[0] not in shape.AGENTS:
            print(wrapped(f"{', '.join(names)}: {textwrap.shorten(re.split(r'(?<=[.;]) ', says)[0].rstrip('.;'), 110, placeholder=' …')}", "  ", "      "))
    print(f"\nMore about one, with its usual value: {ME} help WORD. The value that a file gets: {ME} help WORD FILE")


def all_measures():
    print(wrapped("What is counted in every run of agents. The one that decides stands in “measure” of the file. How to add your own: docs/experiments.md.") + "\n\n" + "\n".join(f"  {m}" for m in experiment.MEASURES))


def known(word, all_, ready):
    """help models. ready(provider) says what is missing, or None."""
    for p, x in models.CATALOG.items():
        ms = [(n, m) for n, m in x["models"].items() if (word or "").lower() in f"{p} {n} {m['label']}".lower() and (all_ or word or m.get("age") == "current")]
        if not ms or p not in ("anthropic", "openai", "gemini", "deepseek", "moonshot", "zai", "azure", "bedrock"):
            continue
        lacks = ready(p); print(f"{bold(p)}: {'ready' if not lacks else lacks}")
        if word or p not in ("azure", "bedrock"):
            for n, m in ms:
                print(f"  {n:<32}${m['in']:g} in, ${m['out']:g} out")
        else:
            print(f"  the same names as {'openai' if p == 'azure' else 'anthropic'}, and others: docs/models.md")
    lacks = ready("local"); print(f"{bold('local')}: {lacks or 'ready'}" + f"\n{bold('mock')}: ready. Made-up agents that act by chance, free, for trying things out")
    print("\n" + wrapped("Prices are US dollars for a million tokens. " + ("" if all_ or word else "Older models: --all. ") + "How to connect each: docs/models.md"))
