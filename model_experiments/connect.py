"""model-experiments connect: links this computer to an account at Model Experiments, once. While it runs, an experiment that its owner starts on the site with
“Run on my computer” runs here, and the open models on this computer answer for the owner's agents there.

This computer opens every connection itself and nothing listens on it. What comes from the site is the description of an experiment, never a command, a path or an
address, and settled() looks at all of it again here. Which models may be used, and what they may cost, is set here with --model and --spend; the site only shows it."""
import datetime, getpass, importlib.util, json, os, pathlib, re, signal, subprocess, sys, threading, time, urllib.parse

from . import ME, engine, experiment, program, sandbox, stream, trial
from .db import connect, one
from .hub import Elsewhere, Hub, Refused, known

KINDS = ("experiment", "test")                          # what the commands of the engine call them. A "program" runs a command of the person, so it starts only from their own keyboard
FREE = ("local", "mock")
OPEN = ("local", "private", "public")                   # each lets more people read the results than the one before
EVERY, LOOK = 3, 15                                     # seconds between two calls to the site, and between two looks at which models are here
PATIENCE = 90                                           # seconds that a stopped experiment has for the calls that are on their way
MOST_RUNS = 1000
SETTINGS = set(engine.DEFAULTS) | {"agents", "actors", "script", "mock"}      # not: an image of one's own, a branch of another run, a plan, whatever a later engine adds beside these
PLAN = {"name", "question", "prediction", "rounds", "seeds", "run", "base", "arms", "against", "idea", "main", "planned", "repeats"}
ID, NAME = r"[0-9a-f]{12}", r"[A-Za-z0-9_-]{1,60}"
ENDED = ("done", "stopped", "refused")                  # an experiment that never goes on
UNLINKED = "The link to the computer was ended"


# ---------- what may come here. The site asks the same before it takes a press ----------
def plan(b):
    """An experiment with agents, or ValueError."""
    if odd := set(b) - PLAN:
        raise ValueError(f"an experiment has no part {', '.join(sorted(map(str, odd)))}")
    seeds, arms, base = b.get("seeds"), b.get("arms"), b.get("base")
    if not isinstance(b.get("name"), str) or not re.fullmatch(NAME, b["name"]):
        raise ValueError("the name of an experiment has letters, digits, - and _")
    if any(not isinstance(b.get(k), str) or not 0 < len(b[k]) <= most for k, most in (("question", 300), ("prediction", 3000))):
        raise ValueError("an experiment needs its question and its prediction")
    if type(b.get("rounds")) is not int or not 1 <= b["rounds"] <= 100_000 or not isinstance(seeds, list) or not seeds or not all(type(s) is int for s in seeds) or len(set(seeds)) < len(seeds):
        raise ValueError("an experiment needs a number of rounds, and a list of different seeds")
    if not isinstance(base, dict) or not isinstance(arms, dict) or not 1 <= len(arms) <= experiment.ARMS or not all(0 < len(a) <= 60 and isinstance(c, dict) for a, c in arms.items()) or not isinstance(b.get("against") or {}, dict):
        raise ValueError(f"an experiment has 1 to {experiment.ARMS} variants, each with the settings it changes")
    if len(arms) * len(seeds) > MOST_RUNS:
        raise ValueError(f"an experiment has up to {MOST_RUNS} runs here")
    for c in (base, *arms.values()):
        if odd := set(c) - SETTINGS:
            raise ValueError(f"{', '.join(sorted(map(str, odd)))}: such a setting works only in a file that you start yourself")
        if any(not isinstance(t, dict) or "server" in t for t in c.get("tools") or []):
            raise ValueError("a tool on a server works only on the site")
        if any(not isinstance(j, dict) or isinstance(j.get("hidden"), dict) for j in c.get("own_jobs") or []):
            raise ValueError("its jobs have hidden tests, which stay on the site")
    experiment.configs(b)
    return b


def settled(kind, b):
    """The description of an experiment as it may run here, or ValueError that says in words why not. Nothing in it names a file, a program or an address."""
    if kind == "program":
        raise ValueError("a program of your own starts only from the command line, because the site never starts commands on your computer")
    if kind not in KINDS or not isinstance(b, dict):
        raise ValueError("this is not an experiment")
    try:
        if kind == "experiment":
            return plan(b)
        more = {k: b[k] for k in ("idea", "held", "parent") if b.get(k) is not None}
        if type(more.get("idea", 0)) is not int or any(not isinstance(more.get(k, ""), str) or len(more.get(k, "")) > 500 for k in ("held", "parent")) or not isinstance(b.get("items") or [], list):
            raise ValueError("the inputs stand in the experiment itself, not in a file")
        return {**trial.check({k: v for k, v in b.items() if k not in ("idea", "held", "parent", "access", "seed", "name")}), **more}
    except (TypeError, KeyError, AttributeError, RecursionError, OverflowError) as e:
        raise ValueError(f"its settings do not fit together ({type(e).__name__})") from None


def asked(kind, b):
    """{(company, model)} that it calls."""
    if kind == "test":
        return {(m["provider"], m["model"]) for m in trial.asked(b)}
    return {(a["provider"], a["model"]) for c in experiment.configs(b).values() for a in [*c["agents"], *filter(None, [c.get("auditor")])]}


def worst(kind, b, usd):
    """The most it can cost, in US dollars: the caps of all its runs together."""
    if all(p in FREE for p, _ in asked(kind, b)):
        return 0
    if kind == "test":
        if not usd > 0:
            raise ValueError("say how much it may spend")
        return usd
    total = 0
    for c in experiment.configs(b).values():
        caps, who = (c.get("caps") or {}).get("usd") or {}, {a["provider"] for a in [*c["agents"], *filter(None, [c.get("auditor")])]} - {*FREE}
        if any(not caps.get(p) for p in who):
            raise ValueError("say how much each run may spend")
        total += sum(caps[p] for p in who)
    return total


def refuses(kind, b, usd, share, may):
    """Why this computer does not take it, or None. may: what its owner allowed on it (Linked.may)."""
    for p, m in sorted(asked(kind, b)):
        if p == "mock" or p == "local" and (m in may["models"] or may["any"] and not re.search(r"cloud(@|$)", m, re.I)):
            continue
        if p == "claude-plan" or not {p, f"{p}/{m}"} & set(may["paid"]):
            return f"Your computer does not allow {m}{'' if p == 'local' else f' from {p}'}. " + (f"Models are allowed on the computer itself: {ME} connect --model " + (m if p == "local" else f"{p}/{m} --spend 5") if p != "claude-plan" else "A subscription cannot run it")
    if (most := worst(kind, b, usd)) > may["left"] + 1e-9:
        return f"It may cost up to ${most:,.2f}, and your computer allows ${may['left']:,.2f} more. The limit is set on the computer itself: {ME} connect --spend DOLLARS"
    if OPEN.index(share) > OPEN.index(may["share"]):
        return f"On your computer you chose that results are {may['share']} at most. It is changed there: {ME} connect --public"
    return None


# ---------- this computer ----------
def plain(s, most=300):
    return re.sub(r"[^ -~\u00a0-\uffff]+", " ", str(s))[:most]      # nothing that could steer a terminal


def folder():
    f = engine.DATA / "from-site"; f.mkdir(parents=True, exist_ok=True); return f


def note(what):
    """The log of this computer: what was started here from the site, when, and from where."""
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {plain(what, 600)}"
    with open(folder() / "log.txt", "a") as f:
        f.write(line + "\n")
    print(line, flush=True)


def write(file, x):
    new = file.with_suffix(".new"); new.write_text(json.dumps(x, ensure_ascii=False)); new.replace(file)


class Job:
    """One experiment that was started here from the site, with its record in a file."""
    def __init__(self, id):
        self.id, self.file, self.spec_file, self.out, self.p = id, folder() / f"{id}.json", folder() / f"{id}.plan.json", folder() / f"{id}.log", None
        self.r = json.loads(self.file.read_text())

    def keep(self, **new):
        self.r.update(new); write(self.file, self.r)

    @property
    def spec(self):
        return json.loads(self.spec_file.read_text())

    @property
    def halt_file(self):
        return experiment.file_of(self.r["name"], self.spec).with_suffix(".stop") if self.r["kind"] == "experiment" else engine.DATA / "tests" / self.r["name"] / "end"

    def begin(self, site, code, local):
        """The engine's own command run, with a file that was written here."""
        r, env = self.r, {k: v for k, v in os.environ.items() if not k.endswith(("EXPERIMENTS_CODE", "EXPERIMENTS_KEY"))}
        env.update(MODEL_EXPERIMENTS_DATA=str(engine.DATA), MODEL_EXPERIMENTS_SETTINGS=str(stream.HERE), **({"MODEL_EXPERIMENTS_LOCAL_MODEL": local} if local else {}))
        if r["share"] != "local":                       # what stays here is started without the way to the site
            env.update(MODEL_EXPERIMENTS_SITE=site, MODEL_EXPERIMENTS_KEY=code)
        with open(self.out, "a") as out:
            self.p = subprocess.Popen([sys.executable, "-m", "model_experiments", "run", str(self.spec_file), "--" + r["share"], "--yes", *(["--usd", str(r["usd"])] if r["kind"] == "test" and r["usd"] else [])], cwd=sandbox.ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        self.keep(state="running", halted=0)

    def halt(self, now=False):
        """Between two calls, or at once. It can go on from there."""
        if not self.halt_file.exists() and self.halt_file.parent.exists():
            if self.r["kind"] == "experiment":
                experiment.halt(self.spec)
            else:
                self.halt_file.touch()
        if not self.r.get("halted"):
            self.keep(halted=time.time())
        if self.p and self.p.poll() is None and (now or time.time() - self.r["halted"] > PATIENCE):
            try:
                os.killpg(self.p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def logs(self):
        """The folder of each run, or of the one experiment with models on their own."""
        return [engine.DATA / n for n in experiment.configs(self.spec)] if self.r["kind"] == "experiment" else [engine.DATA / "tests" / self.r["name"]]

    def progress(self):
        """(how much is done, of how much)"""
        if self.r["kind"] == "experiment":
            s = self.spec; return sum(min(n, s["rounds"]) for n in experiment.rounds(s).values()), s["rounds"] * len(self.logs())
        f = self.logs()[0] / "test.db"
        if not f.exists():
            return 0, 0
        d = trial.connect(f, readonly=True)
        try:
            return trial.progress(d, trial.spec_of(d))
        finally:
            d.close()

    def cost(self):
        """What it has cost so far, from its own logs."""
        total = 0
        for f in self.logs() if self.r["most"] else ():
            if self.r["kind"] == "experiment" and (f / "run.db").exists():
                d = connect(f / "run.db", readonly=True); total += one(d, "SELECT COALESCE(SUM(cost_usd),0) FROM responses"); d.close()
            elif (f / "test.db").exists():
                d = trial.connect(f / "test.db", readonly=True); total += trial.cost(d); d.close()
        return total

    def page(self):
        """The name of what stands at the site by now: a run of it, or the experiment itself."""
        for f in self.logs():
            try:
                return json.loads((f / "stream.json").read_text())["run"]
            except (OSError, ValueError, KeyError):
                pass

    def last(self, runs=True):
        """The last thing that the engine said about it, or about the run that said something last."""
        fs = [f for n in experiment.configs(self.spec) if (f := engine.DATA / "experiments" / f"{n}.log").exists()] if runs and self.r["kind"] == "experiment" else []
        f = max(fs, key=lambda f: f.stat().st_mtime) if fs else self.out
        lines = [x for x in f.read_text(errors="replace").splitlines() if x.strip()] if f.exists() else []
        return plain(lines[-1]) if lines else ""

    def waits(self):
        """What a run waits for, such as a sandbox that is not there."""
        said = self.last(); return said.partition(" ")[2] if " waiting: " in said else ""


class Linked:
    """This computer, linked to one account."""
    def __init__(self, site, code, have):
        self.site, self.code, self.have, self.hub = site, code, have, Hub(code, site, timeout=30)
        self.answers = answering(); self.looked, self.local, self.names, self.told = 0, None, [], None
        self.jobs = {}
        for f in sorted(folder().glob("*.json")):
            if re.fullmatch(ID, f.stem) and (r := json.loads(f.read_text()))["site"] == site and not (r["state"] in ENDED and r.get("told")):
                self.jobs[f.stem] = Job(f.stem)
        for j in self.jobs.values():                    # its process may have outlived the one that started it
            if j.r["state"] == "running":
                j.halt(); j.keep(state="waiting")

    def look(self):
        """Which models answer on this computer now."""
        if time.time() - self.looked > LOOK:
            own = os.environ.get("MODEL_EXPERIMENTS_LOCAL_MODEL"); found = self.answers.found([re.sub(r"/v1/?$", "", own)] if own else self.answers.LOCAL)
            first = next(iter(found.values()), (None,))[0]      # an experiment asks one server; others have names (servers)
            self.local, self.looked = own or first and first + "/v1", time.time()
            self.names = sorted(n for n, (at, *_) in found.items() if at == first and not re.search(r"embed|rerank|whisper|bge-", n, re.I))

    def spent(self):
        """Since the limit was set: what is over at its real cost, what is not at the most it can cost."""
        out = 0
        for f in folder().glob("*.json"):
            if re.fullmatch(ID, f.stem) and (r := json.loads(f.read_text()))["made"] >= self.have.get("since", 0) and r["state"] != "refused":
                out += r["cost"] if r["state"] in ENDED else r["most"]
        return out

    def may(self):
        self.look(); limit, given = self.have.get("spend") or 0, self.have.get("models") or []; paid = [m for m in given if companys(m, self.have)]; named = [m for m in given if m not in paid]
        return dict(any=not named, models=named or self.names, paid=paid, limit=limit, left=max(0, limit - self.spent()), share=self.have.get("share") or "public")

    def tells(self, j):
        r = j.r; out = dict(id=j.id, state={"broke": "paused"}.get(r["state"], r["state"]), press=r["press"], says=r.get("says") or "")
        if r["state"] == "refused":
            return out
        if r["share"] == "local":                       # then the site learns that it runs, and nothing that came out
            return {**out, "says": "It did not run through. The reason stands in the log on your computer." if r["state"] == "broke" else ""}
        if r["state"] == "running" or "of" not in r or not r.get("told"):
            done, of = j.progress(); j.r.update(done=done, of=of, page=j.page())
            if r["state"] == "running":
                out["says"] = j.waits() or out["says"]
        return {**out, **{k: r.get(k) for k in ("done", "of", "page")}}

    def new(self, x):
        """Something that was just pressed. It is written down before anything else happens."""
        if not (isinstance(x, dict) and re.fullmatch(ID, str(x.get("id"))) and x.get("want") in ("go", "pause", "stop") and type(x.get("press")) is int and x.get("share") in OPEN and type(x.get("usd")) in (int, float) and 0 <= x["usd"] <= 10_000):
            raise ValueError("The site sent something that is not an experiment")
        kind, b, no, name = x.get("kind"), x.get("plan"), None, ""
        try:
            b = settled(kind, b); name = f"{trial.named(b['question'])[:40].strip('-')}-{x['id']}"; b = {**b, "name": name}      # a name that no other experiment here has
            no = refuses(kind, b, x["usd"], x["share"], self.may()); most = worst(kind, b, x["usd"])
        except ValueError as e:
            no, most = no or str(e)[:1].upper() + str(e)[1:300], 0
        if not no:
            write(folder() / f"{x['id']}.plan.json", b)
        who = f"“{plain(b.get('question') if isinstance(b, dict) else '', 200)}”, pressed on {plain(x.get('pressed') or 'the site', 60)}"
        write(folder() / f"{x['id']}.json", dict(site=self.site, kind=kind if kind in KINDS else "experiment", name=name, share=x["share"], usd=x["usd"], most=0 if no else most, cost=0, made=time.time(), press=x["press"], state="refused" if no else "waiting", says=no or self.quiet(kind, b, x["share"])))
        note(f"{'refused' if no else 'taken'}  {x['id']}  {who}" + (f". {no}" if no else "")); self.jobs[x["id"]] = Job(x["id"])

    @staticmethod
    def quiet(kind, b, share):
        """Why its results are not sent while it runs, though they may be."""
        why = None if share == "local" else stream.hush(asked(kind, b), f"After the end, on this computer: {ME} publish NAME" if kind == "experiment" else "Then run its file again on this computer with --reviewed")
        return f"Its results are not sent: {why}" if why else ""

    def watch(self):
        """What became of those under way."""
        for j in self.jobs.values():
            if not j.p or j.p.poll() is None:
                continue
            code, j.p, want = j.p.returncode, None, j.r.get("want")
            done, of = j.progress()
            if done >= of > 0 and (code == 0 or j.r["kind"] == "experiment"):
                state = "done"
            elif want in ("stop", "pause"):
                state = {"stop": "stopped", "pause": "paused"}[want]
            else:
                state = "waiting" if j.r.get("halted") or "running already" in j.last(runs=False) else "broke"      # “Go on” can come while it still pauses
            j.keep(state=state, cost=j.cost(), told=False, tried=time.time(), **({"says": f"It broke off: {j.last()}"} if state == "broke" else {})); note(f"{'paused' if state == 'broke' else state}  {j.id}" + (f"  {j.last()}" if state == "broke" else ""))

    def turn(self):
        """One call to the site, and what follows from it."""
        self.watch(); telling = list(self.jobs.values()); states = {j.id: j.r["state"] for j in telling}
        said = self.hub.post("home/work", may=self.may(), jobs=[self.tells(j) for j in telling])["jobs"]
        for j in telling:
            j.r["told"] = True; j.keep()
            if states[j.id] in ENDED:
                del self.jobs[j.id]
        there = {x.get("id"): x for x in said if isinstance(x, dict)}
        for i, x in there.items():
            if i not in self.jobs and not (re.fullmatch(ID, str(i)) and (folder() / f"{i}.json").exists()):
                self.new(x)
        for j in self.jobs.values():
            x = there.get(j.id); want = x["want"] if x and x.get("want") in ("go", "pause") else "stop"      # what the site no longer knows ends here too
            if j.r.get("want") != want:
                j.keep(want=want)
            if j.p and want != "go":
                j.halt()
            elif not j.p and j.r["state"] not in ENDED:
                if want == "stop":
                    j.keep(state="stopped", cost=j.cost(), told=False); note(f"stopped  {j.id}")
                elif want == "pause" and j.r["state"] != "broke":
                    j.keep(state="paused")
                elif want == "go" and (j.r["state"] == "paused" or j.r["state"] == "broke" and x["press"] > j.r["press"]):
                    j.keep(state="waiting", says="")
            if x:
                j.r["press"] = x["press"] if type(x.get("press")) is int else j.r["press"]
        if not any(j.p for j in self.jobs.values()):    # one after the other: they share the model on this computer
            if j := next((j for j in sorted(self.jobs.values(), key=lambda j: j.r["made"]) if j.r["state"] == "waiting" and time.time() - j.r.get("tried", 0) > 10), None):
                j.begin(self.site, self.code, self.local); note(f"started  {j.id}")

    def close(self, why):
        """Ends whatever runs, at once. It is kept and could go on."""
        for j in self.jobs.values():
            if j.r["state"] in ("running", "waiting"):
                j.halt(now=True)
        note(why)

    def answer(self):
        """The other half: the open models here answer for the owner's agents in runs on the site."""
        own = os.environ.get("MODEL_EXPERIMENTS_LOCAL_MODEL"); given = self.have.get("models") or []
        self.answers.serve(self.site, {"Authorization": "Bearer " + self.code, "Origin": self.site, "X-Run": "1", "User-Agent": "model-experiments-home"}, [re.sub(r"/v1/?$", "", own)] if own else self.answers.LOCAL, [m for m in given if not companys(m, self.have)] or None)


COMPANIES = ("anthropic", "openai", "gemini", "deepseek", "moonshot", "zai", "azure", "bedrock")


def companys(m, have):
    """Whether a name is that of a company's model, which costs money. A server on this computer can have one that begins alike, such as openai/gpt-oss-20b in LM Studio (have["here"])."""
    return m.partition("/")[0] in COMPANIES and m not in (have.get("here") or ())


def here():
    own = os.environ.get("MODEL_EXPERIMENTS_LOCAL_MODEL"); x = answering(); return set(x.found([re.sub(r"/v1/?$", "", own)] if own else x.LOCAL))


def answering():
    """The small program that can also be had alone, from the site (model_experiments/web/model-experiments-home.py)."""
    s = importlib.util.spec_from_file_location("model_experiments_home", pathlib.Path(__file__).with_name("web") / "model-experiments-home.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


# ---------- the command ----------
ABOUT = "link this computer to your account once. While this runs, “Run on my computer” on the site starts experiments here"


def options(p):
    p.add_argument("address", nargs="?", help="another address than the site's own"); p.add_argument("--model", action="append", metavar="NAME", help="allow only these models: the name of one on this computer, or COMPANY/MODEL for one that your key pays for. Without it: every open model here, and none that costs money")
    p.add_argument("--spend", type=float, metavar="DOLLARS", help="the most that all experiments from the site may cost together from now on"); program.choice(p); p.add_argument("--new", action="store_true", help="ask for a new code"); p.add_argument("--log", action="store_true", help="show what was started here from the site, when and from where"); p.add_argument("--end", action="store_true", help="end the link, here and at the site")


def address(s):
    u = urllib.parse.urlsplit(s if "://" in s else "https://" + s)
    if not u.hostname or u.username or u.scheme != "https" and not (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
        sys.exit("The address of the site starts with https://")
    return f"{u.scheme}://{u.netloc}"


def linked():
    return stream.settings().get("home") or {}


def end(have):
    if not have:
        sys.exit("This computer is not linked")
    stream.settings(home=None)                          # first here: a link that runs in another window sees it and stops
    try:
        Hub(have["code"], have["site"], timeout=30).post("home/work", end=True)
    except (Refused, OSError) as e:
        if getattr(e, "status", 0) != 401:
            return print(f"Ended here. The site did not hear of it ({e}), so disconnect the computer there too: {have['site']}/account/computer")
    print("The link is ended, here and at the site.")


def settle(a, have):
    """What the owner of this computer allows, from the words of this command and from before."""
    site = address(a.address) if a.address else have.get("site") or stream.SITE
    if a.spend is not None and not 0 <= a.spend <= 100_000:
        sys.exit("--spend is a number of US dollars, such as --spend 5")
    if a.new or site != have.get("site"):
        try:
            known(site)                                 # before anybody types a code for it
        except Elsewhere as e:
            sys.exit(str(e))
        code = (os.environ.get("MODEL_EXPERIMENTS_CODE") or getpass.getpass(f"Your code from {site}/account/computer (it stays hidden): ")).strip(); have = dict(site=site, code=code)
        if not code.startswith("home-"):
            sys.exit(f"This is not a code for a computer. Get one at {site}/account/computer")
    if a.model:
        have = {**have, "models": a.model, "here": sorted(here() & {*a.model}) if any("/" in m for m in a.model) else []}
    if a.spend is not None:
        have = {**have, "spend": a.spend, "since": time.time()}
    if a.share or "share" not in have:
        have = {**have, "share": a.share or stream.chosen() or "public"}
    if any(companys(m, have) for m in have.get("models") or []) and not have.get("spend"):
        sys.exit("A model that costs money needs a limit for all experiments together, such as --spend 5")
    return have


def main(a):
    if a.log:
        f = folder() / "log.txt"; return print(f.read_text().rstrip() if f.exists() else "Nothing was started here from the site yet.")
    have = linked()
    if a.end:
        return end(have)
    have = settle(a, have)
    try:
        with sandbox.alone(folder() / "lock", "This computer is linked already, in another window. Stop it there first"):
            hold(have)
    except sandbox.Busy as e:
        sys.exit(str(e))


def hold(have):
    """Until somebody stops it, here or at the site."""
    def leave(*_):
        raise KeyboardInterrupt
    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, leave)
    me, told, first = Linked(have["site"], have["code"], have), None, True
    try:
        while True:
            try:
                me.turn()
                if first:
                    first = False; stream.settings(home=have); may = me.may(); threading.Thread(target=me.answer, daemon=True).start()
                    print(f"Linked to {me.site}. Leave this open: “Run on my computer” there starts experiments here.\nModels: " + (", ".join(have.get("models") or []) or f"every open model on this computer ({', '.join(may['models'][:8]) or 'none is running now; start Ollama or LM Studio'}), none that costs money")
                          + (f"\nMoney: ${may['left']:,.2f} of ${may['limit']:,.2f} left" if may["limit"] else "") + f"\nResults: {'they stay here' if may['share'] == 'local' else 'you choose on the page where they go' + (', but never to everyone' if may['share'] == 'private' else '')}\nChange it with --model, --spend, --public, --private or --local. End the link with --end.", flush=True)
                if told:
                    told = None; print("Connected again.", flush=True)
            except Refused as e:
                if e.status == 401 and first:
                    sys.exit(f"The site does not accept this code. Get a new one at {me.site}/account/computer, then: {ME} connect --new")
                if e.status == 401:
                    if linked().get("code") == me.code:
                        stream.settings(home=None)
                    me.close("The link was ended, so nothing from the site runs here any more"); sys.stdout.flush(); os._exit(1)      # an answer on its way would hold up the end
                if str(e) != told:
                    told = str(e); print(f"The site said: {plain(told)}", flush=True)
            except (OSError, ValueError, KeyError) as e:      # what runs goes on; nothing new starts
                if str(e) != told:
                    told = str(e); print(f"No connection to the site: {plain(told)}. Trying again.", flush=True)
            for _ in range(EVERY if not told else 3 * EVERY):
                time.sleep(1)
                if not first and linked().get("code") != me.code:
                    me.close("The link was ended on this computer, so nothing from the site runs here any more"); os._exit(0)
    except KeyboardInterrupt:
        me.close(f"This computer is no longer connected. What was running is paused, and goes on when you start this again: {ME} connect"); sys.stdout.flush(); os._exit(0)
