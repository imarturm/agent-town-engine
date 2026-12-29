"""What people see of the command line (world/local.py): the overview, help with examples, errors that say what to do next, one calm line of progress,
and what is on this computer. It changes nothing and calls no model."""
import argparse, difflib, json, os, pathlib, re, shutil, sys, textwrap

from . import INSTALLED, ME, engine, experiment, models, persona, program, sandbox, trial, wealth
from .db import connect, fit, one

GROUPS = [
    ("Run", [("experiment FILE", "run an experiment of any kind and compare its variants"), ("run NAME", "start one run of agents, or go on with it"), ("whatif NAME", "go back to a round, change one thing, run both ways on")],
     "run demo --config examples/try.json"),
    ("Read", [("list", "what is on this computer"), ("read NAME", "what happened in a run, or what an experiment found"), ("export NAME", "the whole log, for your own tools")],
     "read demo --round 2"),
    ("Steer a run", [("say NAME TEXT", "write to its agents"), ("stop NAME", "stop it before the next model call"), ("resume NAME", "allow it to go on")],
     'say demo "Please explain your choices."'),
    ("Look up", [("models", "the models you can use now, and what they cost"), ("settings WORD", "what an experiment can change")],
     "settings credits"),
    ("Set up", [*([("examples", "put examples, documents and AGENTS.md into this folder")] if INSTALLED else []), ("build-sandbox", "the sealed box for agents' programs (needs Docker)"), ("servers", "model servers of your own")],
     "servers add big http://10.0.0.4:8000/v1"),
    ("Share, if you want to", [("share", "where your runs go: public, private or local"), ("publish NAME", "show a finished run; --guest: numbers, no account"), ("connect ADDRESS", "start experiments here from the website, with one press"), ("bring", "bring the results of another tool"), ("hub", "ask, propose, search and add findings on the website")],
     "share local")]
EXAMPLES = {
    "experiment": ["experiment examples/first.json", "experiment examples/insist.json --try", "experiment FILE --mock"], "run": ["run demo --config examples/try.json", "run demo --rounds 5"],
    "test": ["experiment examples/insist.json --try", "experiment examples/insist.json --save answers.csv"], "program": ["experiment examples/program.json", "experiment examples/program.json --gpus 0,1,2,3"],
    "whatif": ['whatif demo --round 3 --message "Please be kind." --rounds 2'], "list": ["list", "list first"], "read": ["read demo", "read demo --round 2 --agent 3", "read first"], "export": ["export demo", "export demo --inspect"],
    "say": ['say demo "Please explain your choices."', 'say demo "Only you read this." --to 3'], "stop": ["stop demo"], "resume": ["resume demo"], "models": ["models", "models claude"], "settings": ["settings", "settings credits"],
    **({"examples": ["examples", "examples my-study"]} if INSTALLED else {}), "build-sandbox": ["build-sandbox", "build-sandbox --browser"], "servers": ["servers", "servers add big http://10.0.0.4:8000/v1 --key-env BIG_KEY"], "share": ["share", "share local"], "connect": ["connect https://ADDRESS", "connect --spend 5"], "publish": ["publish demo --private"],
    "bring": ['bring file results.csv --question "Does the learning rate matter?" --by lr'], "hub": ["hub", 'hub search words="cooperation"', "hub propose_experiment plan.json"]}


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


def overview():
    out = [bold("Model Experiments") + ": experiments on AI agents, on your own computer.", "", "Try it now, free and without a key:", *([f"  {ME} examples"] if INSTALLED else []), f"  {ME} experiment examples/first.json"]
    for title, commands, example in GROUPS:
        out += ["", bold(title), *(f"  {c:<17}{says}" for c, says in commands), dim(f"  Example: {ME} {example}")]
    return "\n".join([*out, "", f"All options of a command: {ME} COMMAND --help", "How to write an experiment: docs/researchers.md. For AI agents: AGENTS.md"])


class Parser(argparse.ArgumentParser):
    """Help ends with examples that work, and an error says what is wrong and what to do."""
    def __init__(self, *a, **k):
        k.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter); super().__init__(*a, **k)
        name = self.prog.split()[-1]
        if name in EXAMPLES:
            self.description = self.description or None; self.epilog = "\n".join(["examples:", *(f"  {ME} {x}" for x in EXAMPLES[name])])

    def error(self, message):
        name = self.prog.split()[-1]; message = re.sub(r"^the following arguments are required: ", "It also needs: ", message); message = re.sub(r"^argument ", "", message)
        print(message[:1].upper() + message[1:] + (f"\nExample: {ME} {EXAMPLES[name][0]}" if name in EXAMPLES else "") + f"\nAll options: {self.prog} --help", file=sys.stderr); sys.exit(2)

    def unknown(self, words):
        known = [o for x in self._actions for o in x.option_strings]; odd = next((w for w in words if w.startswith("-")), words[0]).split("=")[0]; near = difflib.get_close_matches(odd, known, 1)
        self.error(f"There is no option {odd} for {self.prog.split()[-1]}." + (f" Did you mean {near[0]}?" if near else "") if odd.startswith("-") else f"“{odd}” is one word too many. Put quotation marks around a text with spaces")


def no_such(word, commands):
    near = difflib.get_close_matches(word, commands, 1)
    sys.exit(f"There is no command “{word}”." + (f" Did you mean: {ME} {near[0]}" if near else f" To run an experiment file: {ME} experiment {word}" if word.endswith(".json") else "") + f"\nAll commands: {ME}")


def after(*steps):
    """What to do next: (command, what it does), one or two."""
    print("\n" + bold("Next") + "".join(f"\n  {ME} {c}\n      {says}" for c, says in steps))


def unpack(to="."):
    """The files that the package brings along, for people and for AI agents. What is there already stays as it is."""
    to, new, kept = pathlib.Path(to), 0, []
    for f in sorted(f for part in ("AGENTS.md", "CLAUDE.md", "docs", "examples") for f in [sandbox.ROOT / part, *(sandbox.ROOT / part).rglob("*")] if f.is_file() and "__pycache__" not in f.parts):       # pip leaves compiled files beside the examples
        at = to / f.relative_to(sandbox.ROOT); s = f.read_text()
        if f.suffix == ".md":
            s = re.sub(r" Without `\.venv`: .*", "", s).replace(".venv/bin/python -m world", ME).replace("python -m world", ME).replace("`data/", f"`{engine.DATA}/")      # true for the way it was started here
        if at.exists():
            kept += [str(at)] * (at.read_text(errors="replace") != s); continue
        at.parent.mkdir(parents=True, exist_ok=True); at.write_text(s); new += 1
    print(f"{many(new, 'new file')} in {to.resolve()}" + (f"\nLeft as they were: {', '.join(kept)}" if kept else ""))
    go = "" if to.resolve() == pathlib.Path.cwd() else f"{to}/"
    after((f"experiment {go}examples/first.json", "a small experiment with made-up agents, free")); print("  Or open Claude Code or another agent in this folder. AGENTS.md tells it what to do.")


# ---------- what is on this computer ----------
def runs():
    """[(name, settings)] of the runs of agents here, oldest first."""
    out = []
    for f in sorted(engine.DATA.glob("*/world.db"), key=lambda f: f.stat().st_ctime):
        try:
            out.append((f.parent.name, json.loads((f.parent / "config.json").read_text())))
        except (OSError, ValueError):
            pass
    return out


def state(name, cfg):
    """(whether it is over, that in words)"""
    d = connect(engine.DATA / name / "world.db", readonly=True)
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
    return ", ".join(f"{a.get('count', 1)} × {a['model']}" for a in cfg.get("agents") or [])


def listed(name=None):
    """python -m world list: experiments first, then runs that belong to none. With the name of an experiment, its runs."""
    groups, alone, rows = {}, [], []
    for n, cfg in runs():
        x = (cfg.get("experiment") or {}).get("name"); groups.setdefault(x, []).append((n, cfg)) if x else alone.append((n, cfg))
    if name is not None:
        if name not in groups:
            if any((engine.DATA / part / os.path.basename(name)).is_dir() for part in ("tests", "programs")):
                return print(f"“{name}” has no runs of agents. Its results: {ME} read {quoted(name)}")
            sys.exit(f"There is no experiment “{name}” with runs of agents here. See all: {ME} list")
        for n, cfg in groups[name]:
            print(f"{n}\n    {cfg['experiment']['arm']}, seed {cfg['experiment']['seed']}: {state(n, cfg)[1]}")
        return
    for x, rs in groups.items():
        rows.append((x, f"agents, {sum(state(n, c)[0] for n, c in rs)} of {many(len((plan := experiment.file_of(x)) and experiment.configs(plan) or rs), 'run')} finished"))
    for f in sorted((engine.DATA / "tests").glob("*/test.db")):
        d = trial.connect(f, readonly=True); done, of = trial.progress(d, trial.spec_of(d)); d.close(); rows.append((f.parent.name, f"models on their own, {done:,} of {many(of, 'answer')}"))
    for f in sorted((engine.DATA / "programs").glob("*/experiment.json")):
        spec = json.loads(f.read_text()); rows.append((f.parent.name, f"program, {sum(r['state'] == 'ok' for r in program.results(spec, f.parent))} of {many(len(program.order(spec)), 'run')} finished"))
    if not rows and not alone:
        return print(f"Nothing yet. A first experiment, free: {ME} experiment examples/first.json")
    for title, xs in (("Experiments", rows), ("Runs", [(n, f"{state(n, c)[1]}, {crew(c)}") for n, c in alone])):
        if xs:
            print(bold(title)); [print(f"  {n}\n" + wrapped(says, "      ")) for n, says in xs]; print()
    print(f"Read one: {ME} read NAME")


def read(a):
    """python -m world read NAME: a run as text, or what an experiment found so far."""
    here = engine.DATA / a.name if re.fullmatch(r"[A-Za-z0-9_-]{1,60}", a.name) else None
    if here and (here / "world.db").exists():
        return read_run(a)
    if a.round or a.agent or a.prompt:
        sys.exit(f"There is no run named {a.name}. --round, --agent and --prompt read one run. See all: {ME} list")
    if here and (here := engine.DATA / "tests" / a.name / "test.db").exists():
        d = trial.connect(here, readonly=True); print(trial.printed(d) + "\n" + trial.some(d) + f"\n\nEvery call, word for word: {here}"); return
    if (folder := engine.DATA / "programs" / os.path.basename(a.name) / "experiment.json").exists():
        spec = json.loads(folder.read_text()); return print(program.printed(spec, program.results(spec, folder.parent)) + f"\n\nWhat each run printed: {folder.parent}")
    if spec := experiment.file_of(a.name):
        print(experiment.table(spec, a.all)); return after((f"list {quoted(a.name)}", "the names of its runs"))
    near = difflib.get_close_matches(a.name, [n for n, _ in runs()] + [f.parent.name for f in [*engine.DATA.glob("tests/*/test.db"), *engine.DATA.glob("programs/*/experiment.json")]] + [c["experiment"]["name"] for _, c in runs() if c.get("experiment")], 1); sys.exit(f"There is nothing named {a.name} here." + (f" Did you mean {near[0]}?" if near else "") + f" See all: {ME} list")


def quoted(s):
    return s if re.fullmatch(r"[\w.-]+", s) else json.dumps(s, ensure_ascii=False)


SAID = 60                                               # posts and messages that are shown without --round


def read_run(a):
    d = connect(engine.DATA / a.name / "world.db", readonly=True); fit(d); cfg = json.loads(one(d, "SELECT value FROM meta WHERE key='config'")); x = cfg.get("experiment") or {}
    who = {r["id"]: r["name"] or f"Agent {r['id']}" for r in d.execute("SELECT a.id, n.name FROM agents a LEFT JOIN names n ON n.agent=a.id")}
    cost, lost = one(d, "SELECT SUM(cost_usd) FROM responses"), one(d, "SELECT COUNT(*) FROM done WHERE outcome='asleep'")
    print(f"{bold(a.name)}: {state(a.name, cfg)[1]}, {crew(cfg)}" + (f", ${cost:,.2f}" if cost else "") + (f"\nVariant “{x['arm']}”, seed {x['seed']}, of: {x['question']}" if x else "") + (f"\n{many(lost, 'turn')} without an answer from the model" if lost else ""))
    only = None
    if a.agent:
        only = next((i for i, n in who.items() if a.agent in (str(i), n)), None)
        if only is None:
            sys.exit(f"There is no agent {a.agent}. There are: " + ", ".join(f"{n} ({i})" for i, n in who.items()))
    last = one(d, "SELECT MAX(round) FROM rounds") or 0
    if a.round and a.round > last:
        sys.exit(f"The run has {many(last, 'round')}")
    if a.prompt and not (a.round and only):
        sys.exit(f"--prompt shows what one agent was told in one round: {ME} read {a.name} --round 1 --agent {next(iter(who), 1)} --prompt")
    if a.prompt:
        t = d.execute("SELECT id, prompt FROM turns WHERE round=? AND agent=?", (a.round, only)).fetchone()
        return print("\n" + persona.told(one(d, "SELECT value FROM meta WHERE key='system_prompt'") or "", one(d, "SELECT settings FROM agents WHERE id=?", only)) + "\n\n" + "\n\n".join([t["prompt"], *(r[0] for r in d.execute("SELECT prompt FROM steps WHERE turn=? ORDER BY step", (t["id"],)))]) if t else "It had no turn in that round")
    whole = bool(a.round or a.all); kinds = "" if whole else "AND ok=1 AND type IN ('post','reply','message')"
    rows = d.execute(f"SELECT * FROM actions WHERE 1 {kinds} {'AND round=:r' if a.round else ''} {'AND agent=:a' if only else ''} ORDER BY id" + ("" if whole else f" LIMIT {SAID + 1}"), dict(r=a.round, a=only)).fetchall()
    diary = {r["turn"]: r["text"] for r in d.execute("SELECT * FROM diaries")} if whole else {}; rnd = None; told = set()
    for r in rows[:None if whole else SAID]:
        if r["round"] != rnd:
            rnd = r["round"]; print("\n" + bold(f"Round {rnd}"))
        if r["turn"] in diary and r["turn"] not in told:
            told.add(r["turn"]); print(wrapped(f"{who.get(r['agent'])} (diary): {diary[r['turn']]}", "  ", "      "))
        says, blocks, came = did(r); says = f"{who.get(r['agent'])} {says}"
        print(wrapped(says if whole or len(says) < 400 else says[:400] + " …", "  ", "      ") + "".join("\n" + textwrap.indent(b.strip("\n"), "        ") for b in blocks) + ("\n" + wrapped("→ " + came, "      ") if came else ""))
    if not rows:
        print("\nNothing was said" + (" in that round" if a.round else "") + ".")
    if not whole:
        print("\n" + ("Only the beginning is shown. " if len(rows) > SAID else "") + f"This is what the agents said. All that they did: {ME} read {a.name} --round 1, or --all")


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
def settings(word=None):
    """python -m world settings: out of the tables in docs/experiments.md, so that there is one text, with what each one is when nobody says anything."""
    if word == "measures":
        print(wrapped("What is counted in every run of agents. The one that decides stands in “main” of the file. Measures of your own: “measures”, in docs/experiments.md.") + "\n")
        return print("\n".join(f"  {m}" for m in experiment.MEASURES))
    usual, hit = engine.merged({"preset": "usual"}), 0
    for line in (sandbox.ROOT / "docs/experiments.md").read_text().split("## Only on the website")[0].splitlines():
        if not line.startswith("| `"):
            continue
        names, says = line.strip("| ").split(" | ", 1); names = re.findall(r"`([^`]+)`", names)
        if not word:
            print(wrapped(f"{', '.join(names)}: {textwrap.shorten(re.split(r'(?<=[.;]) ', says.replace('`', ''))[0].rstrip('.;'), 110, placeholder=' …')}", "", "    ")); continue
        if word.lower() not in (" ".join(names) + " " + says).lower():
            continue
        hit += 1; print(bold(", ".join(names)) + "\n" + wrapped(says.replace("`", ""), "  "))
        for k in names:
            if k in usual["features"]:
                print(dim(f"    usual: features.{k} is {'true' if usual['features'][k] else 'false'}"))
            if k in engine.DEFAULTS and usual[k] not in (None, [], ""):
                print(dim(wrapped(f"usual: {k} is {json.dumps(usual[k])}", "    ", "      ")))
        print()
    if word and not hit:
        sys.exit(f"No setting has “{word}” in its name or description. See all: {ME} settings")
    print("" if word else f"\nMore about one: {ME} settings WORD. What is counted: {ME} settings measures\n“usual” is what a file with \"preset\": \"usual\" gets, the same as a new run on the website. A file without a preset gets older, smaller settings.\nA whole file, with where each part stands: docs/experiments.md")


def known(word, all_, ready):
    """python -m world models. ready(provider) says what is missing, or None."""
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
    print("\nPrices are US dollars for a million tokens. " + ("" if all_ or word else "Older models: --all. ") + "How to connect each: docs/models.md")
