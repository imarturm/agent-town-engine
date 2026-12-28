"""Shows a run on this computer at Model Experiments, while it runs or after its end. What leaves this computer: the log's rows, without
your email address, name, folders and keys, and without the models' raw answers. Nothing is sent before you chose once,
when you connect a key: public, private or local (program.SHARE). What runs on a subscription is sent only by hand."""
import json, os, pathlib, re, sys, threading, time

from . import ME, engine, experiment, mine, program, sandbox, trial
from .db import TABLES, connect, fit, one
from .hub import SITE, Hub, Refused
from .site import scrub

HERE = pathlib.Path(os.environ.get("MODEL_EXPERIMENTS_SETTINGS") or mine(".model-experiments.json")).absolute()
EVERY, PART, ROWS = 5, 1_500_000, 2000                  # seconds between two looks; characters and rows sent at once
WHOLE = 4_600_000                                       # characters of a file that can still be sent
LEFT = {"meta", "joins", "leaves", "labels", "alerts", "moments"}
OWN = {"seed", "max_rounds", "caps", "sandbox", "accept_account_details_in_prompt", "plan_max_utilization", "mock"}      # settings of this computer, or that the site is told in another way
LOOSE = {"done", "offer_results", "payments"}           # their numbers do not count up
KEY = {t: cols.split()[0] for t, cols in TABLES.items() if t not in LEFT}


def settings(**new):
    try:
        have = json.loads(HERE.read_text())
    except (OSError, ValueError):
        have = {}
    if new:
        have.update(new)
        f = os.open(HERE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(f, "w") as out:
            json.dump(have, out, indent=1)
    return have


SHARE, HOW = program.SHARE, f"{ME} share public, private or local"
ABOUT = "where your runs go: public, private or local. Without a word it shows what you chose"


def options(p):
    p.add_argument("to", choices=tuple(SHARE), nargs="?", metavar="public|private|local")


def key_():
    return os.environ.get("MODEL_EXPERIMENTS_KEY") or settings().get("key")


def chosen():
    """What was chosen once: public, private or local, or None. Older settings hold True or False."""
    v = settings().get("stream")
    return None if v is None else {True: "public", False: "local"}.get(v, v) if v in (True, False, *SHARE) else "local"


def share(to=None, say=print):
    """python -m world share: shows the choice, or changes it."""
    if to:
        settings(stream=to)
    if not (to := chosen()):
        return say(f"You have not chosen yet, so nothing is sent. Choose with: {HOW}")
    lacks = [] if to == "local" else [x for x, there in ((f"a key from {SITE}/account/security in MODEL_EXPERIMENTS_KEY", key_()), ("the address of the site in MODEL_EXPERIMENTS_SITE", "MODEL_EXPERIMENTS_SITE" in os.environ)) if not there]
    say(f"You chose {to}. {SHARE[to]}" + (f"\nNothing is sent yet: that needs {' and '.join(lacks)}." if lacks else "") + f"\nTo change it: {HOW}")


def ask(say=print, read=input):
    """Where runs go, chosen once by a person: public, private or local. The answer stays until `python -m world share` changes it."""
    if to := chosen():
        return to
    if "MODEL_EXPERIMENTS_SITE" not in os.environ:             # the site has no public address yet, so there is nowhere to send them
        return "local"
    if not sys.stdin.isatty():                          # a script cannot choose for a person who may have unpublished work here
        say(f"Nothing is sent to Model Experiments, because you have not chosen yet where your runs go. Choose once: {HOW}")
        return "local"
    say("\nWhere should your runs go?\n\n" + "".join(f"  {w:<9}{says}{' Suggested.' if w == 'public' else ''}\n" for w, says in SHARE.items()) + f"""
Public and private runs are sent to Model Experiments ({SITE}) while they run. Your email address, name, folders and keys are taken out first.
Nothing else is taken out, and the owner of the site can read private runs too.
Runs on a subscription are never sent by themselves. You are asked only once. To change it later: {HOW}
""")
    to = None
    while to not in SHARE:
        to = read("Type public, private or local (Enter: public): ").strip().lower() or "public"
    if to != "local" and not key_():
        key = read(f"Sending needs a key. Make one at {SITE}/account/security that can start experiments, and paste it here (Enter: not now): ").strip()
        if not key:
            say("Nothing is sent. You are asked again next time.")
            return "local"
        settings(key=key)
    settings(stream=to)
    return to


def wanted(a):
    """Where what starts now goes: as this command says, or else as chosen once."""
    if not a.share or a.share == "local":
        return a.share or ask()
    if "MODEL_EXPERIMENTS_SITE" not in os.environ:
        sys.exit("Say where to show it: set MODEL_EXPERIMENTS_SITE to the address of Model Experiments. With --local it stays on this computer")
    if not key_():
        sys.exit(f"Showing it needs a key that may start experiments, from {SITE}/account/security: set MODEL_EXPERIMENTS_KEY. With --local it stays on this computer")
    return a.share


def shown(a):
    """How something is shown that a person sends by hand: to everyone, unless they said private here or once for all."""
    return a.share or ("private" if chosen() == "private" else "public")


def company(a):
    return [a["provider"] or "", a["model"] or ""]


def small(r):
    """A shared file that is too large to send stays here, and the site says so."""
    s = r.get("text", "")
    return r if len(s) <= WHOLE else {**r, "text": s[:s.index(",") + 1] if s.startswith("data:") else f"This file has {len(s):,} characters, too many to send. It is on the computer that made the run."}


class Stream:
    """One run on its way to the site."""
    base, page = "brought", "/worlds/"

    def __init__(self, name, hub=None, access="public", title=None, reviewed=False, folder=None):
        self.name, self.dir, self.reviewed = name, folder or engine.run_dir(name), reviewed
        self.hub, self.access, self.title = hub or Hub(key=key_()), access, title
        self.file, self.end, self.thread = self.dir / "stream.json", threading.Event(), None
        self.refused = False
        try:
            self.at = json.loads(self.file.read_text())
        except (OSError, ValueError):
            self.at = {}
        if self.at.get("site") != self.hub.site:
            self.at = {}

    @property
    def link(self):
        return f"{self.hub.site}{self.page}{self.at['world']}"

    @property
    def until(self):
        return "\n" + program.UNTIL if self.at.get("access") == "private" else ""

    def begin(self):
        if "world" in self.at:
            return
        d = connect(self.dir / "world.db", readonly=True)
        try:
            cfg = json.loads(one(d, "SELECT value FROM meta WHERE key='config'"))
            crowd = sorted({tuple(company(a)) for a in d.execute("SELECT provider, model FROM agents")})
            system = one(d, "SELECT value FROM meta WHERE key='system_prompt'")
        finally:
            d.close()
        x = cfg.get("experiment"); whole = x and experiment.file_of(x["name"])
        if whole and whole["arms"].get(x["arm"]) == x.get("change"):      # the file as it is now, unless it has become another experiment since
            x = {**x, "plan": {"base": {k: v for k, v in whole["base"].items() if k not in OWN}, "arms": whole["arms"], "against": whole.get("against") or {}}}
        said = self.hub.post("brought", **scrub.clean(dict(title=self.title or (f"{x['name']}: {x['arm']}, run {x['seed']}"[:80] if x else self.name), access=self.access, config={k: v for k, v in cfg.items() if k != "seed"}, system=system, models=[list(x) for x in crowd], reviewed=self.reviewed, stripped=scrub.knows(), experiment={k: v for k, v in x.items() if k in ("name", "arm", "seed", "question", "prediction", "change", "idea", "main", "planned", "repeats", "plan")} if x else None)))
        self.keep(dict(site=self.hub.site, world=said["name"], access=self.access, have={}, loose={}))

    def keep(self, at):
        self.at = at
        new = self.file.with_suffix(".new"); new.write_text(json.dumps(at)); new.replace(self.file)

    def parts(self):
        """What the site does not have yet, in pieces. Rows of one moment, so nothing refers to a row that was not there."""
        d = connect(self.dir / "world.db", readonly=True)
        try:
            fit(d); d.execute("BEGIN")
            part, n, long = {}, 0, 0
            for t, k in KEY.items():
                since, last = self.at["have"].get(t, 0), self.at["loose"].get(t, "")
                rows = d.execute(f"SELECT * FROM {t} WHERE at>=? ORDER BY at", (last,)) if t in LOOSE else d.execute(f"SELECT * FROM {t} WHERE {k}>? ORDER BY {k}", (since,))
                for r in rows:
                    r = {c: v for c, v in dict(r).items() if v is not None}; r = scrub.clean(small(r) if t == "files" else r)
                    size = len(json.dumps(r, ensure_ascii=False))
                    if part and (long + size > PART or n >= ROWS):
                        yield part
                        part, n, long = {}, 0, 0
                    part.setdefault(t, []).append(r); n += 1; long += size
            if part:
                yield part
        finally:
            d.close()

    def send(self, over=False):
        """Everything new. Returns how many rows went out."""
        self.begin(); n = 0
        for part in self.parts():
            new = sum(len(x) for t, x in part.items() if t not in LOOSE) or any(x[-1]["at"] != self.at["loose"].get(t) for t, x in part.items())
            if not new:
                continue
            have = self.hub.post(f"{self.base}/{self.at['world']}", rows=part)["have"]
            self.keep({**self.at, "have": have, "loose": {**self.at["loose"], **{t: x[-1]["at"] for t, x in part.items() if t in LOOSE}}})
            n += sum(map(len, part.values()))
        if over:
            self.hub.post(f"{self.base}/{self.at['world']}", over=True, ended=self.ended())
        return n

    def ended(self):
        """Why it ended early, for a test whose owner said so."""

    def start(self, say=print):
        """Beside a run while it goes on. Whatever goes wrong here never touches the run."""
        def go():
            told = wait = None
            while not self.end.wait(wait or EVERY):
                try:
                    first = "world" not in self.at
                    self.send(); wait = None
                    if first:
                        say(f"Live at {self.link}{self.until}")
                except Exception as e:
                    if str(e) != told:
                        told = str(e); say(f"Not shown at Model Experiments: {told}. The run goes on.")
                    if isinstance(e, Refused) and 400 <= e.status < 500 and e.status != 429:
                        self.refused = True
                        return
                    wait = min(600, 2 * (wait or EVERY))
        self.thread = threading.Thread(target=go, daemon=True); self.thread.start()
        return self

    def stop(self, over, say=print):
        self.end.set()
        if self.thread:
            self.thread.join(timeout=180)
        try:
            if not self.refused:                        # a short world ends before its first part went out
                first = "world" not in self.at
                self.send(over)
                if first:
                    say(f"To see at {self.link}{self.until}")
        except Exception as e:
            say(f"The last part was not sent: {e}. Send it with: {ME} publish {self.name}")


def guard(d):
    """What to do with each row before it leaves. Where the owner's address was in the prompts (a Claude plan without a token), a text that hints at them stays here."""
    spec = trial.spec_of(d)
    if all(m["provider"] != "claude-plan" for m in trial.asked(spec)) or one(d, "SELECT value FROM meta WHERE key='address'") == "":
        return lambda r: r
    hints = scrub.hinting(json.dumps({k: v for k, v in spec.items() if k != "judge" or trial.judge_of(spec)}, ensure_ascii=False))
    def held(k, v):
        if k not in ("text", "reasoning", "sent", "error", "tool") or not hints(v):
            return v
        return trial.HELD if k != "tool" else json.dumps(dict(json.loads(v), input=None, output=trial.HELD))
    return lambda r: {k: held(k, v) for k, v in r.items()}


class Answers(Stream):
    """One experiment with models on their own on its way to the site (world/trial.py)."""
    base, page = "tests/brought", "/experiments/"

    def __init__(self, folder, idea=None, held=None, **more):
        super().__init__(folder.name, folder=folder, **more)
        self.idea, self.held = idea, held

    def spec(self):
        d = trial.connect(self.dir / "test.db", readonly=True)
        try:
            return trial.spec_of(d)
        finally:
            d.close()

    def ended(self):
        return (self.spec().get("ended") or {}).get("why")

    def begin(self):
        if "world" in self.at:
            return
        spec = self.spec()
        if e := spec.pop("ended", None):                # as it was planned. The site ends it by the same rule, once all of it is there
            spec["times"] = e["of"]
        said = self.hub.post(self.base, **scrub.clean(dict(test={k: v for k, v in spec.items() if k not in ("parent", "seed")}, parent=spec.get("parent"), idea=self.idea, held=self.held, access=self.access, reviewed=self.reviewed, stripped=scrub.knows())))
        self.keep(dict(site=self.hub.site, world=said["name"], access=self.access, have={}, loose={}))

    def stop(self, over, say=print):
        super().stop(over, say); d = trial.connect(self.dir / "test.db", readonly=True)
        try:
            keep = guard(d); n = sum(trial.HELD in (r.get("text"), r.get("reasoning")) for r in (keep(dict(r)) for r in d.execute("SELECT text, reasoning FROM calls")))
        finally:
            d.close()
        if n:
            say(f"{n} replies hint at your name or address, so their text stayed on this computer.")

    def parts(self):
        d = trial.connect(self.dir / "test.db", readonly=True)
        try:
            part, n, long = {}, 0, 0; keep = guard(d)
            for t in ("calls", "answers"):
                for r in d.execute(f"SELECT * FROM {t} WHERE id>? ORDER BY id", (self.at["have"].get(t, 0),)):
                    r = scrub.clean(keep({c: v for c, v in dict(r).items() if v is not None})); size = len(json.dumps(r, ensure_ascii=False))
                    if part and (long + size > PART or n >= ROWS):
                        yield part
                        part, n, long = {}, 0, 0
                    part.setdefault(t, []).append(r); n += 1; long += size
            if part:
                yield part
        finally:
            d.close()


def made_up(spec):
    """The same experiment with made-up agents or answers in place of every model: free, to see that a file works before anything is spent. It has a name of its own."""
    spec = json.loads(json.dumps(spec)); fake = lambda m: {**m, "provider": "mock"} if isinstance(m, dict) else m
    spec["name"] = f"{spec.get('name') or trial.named(str(spec.get('question')))}-mock"
    if "prompts" in spec:
        spec["models"] = [fake(m) for m in spec.get("models") or []]
        if isinstance(spec.get("judge"), dict) and spec["judge"].get("model"):
            spec["judge"]["model"] = fake(spec["judge"]["model"])
        return spec
    for c in (spec.get("base"), *(spec.get("arms") or {}).values()):
        if isinstance(c, dict):
            c.pop("caps", None)
            if isinstance(c.get("agents"), list):
                c["agents"] = [fake(m) for m in c["agents"]]
            if c.get("auditor"):
                c["auditor"] = fake(c["auditor"])
    return spec


def try_out(a):
    """python -m world test FILE: ask the models on this computer or through one's own keys, and show it at Model Experiments if the person wants that."""
    file = pathlib.Path(a.file); spec = json.loads(file.read_text())
    if not isinstance(spec, dict):
        sys.exit("The file holds one experiment, in {}")
    if getattr(a, "mock", False):
        spec = made_up(spec); a.share = "local"
    idea, access, held = spec.pop("idea", None), spec.pop("access", None), spec.pop("held", None)
    try:
        if isinstance(spec.get("items"), dict):
            spec["items"] = trial.from_file(spec["items"], file.parent)
        spec = trial.check(spec, home=True); name = spec.setdefault("name", trial.named(spec["question"])); folder = engine.DATA / "tests" / name
        if getattr(a, "table", False):
            if not (folder / "test.db").exists():
                raise trial.Bad("This experiment has not begun on this computer")
            return print(trial.printed(trial.connect(folder / "test.db", readonly=True)))
        who = [(m["provider"], m["model"]) for m in trial.asked(spec)]; why = hush(who, "Look through the answers, then run the same command with --reviewed")
        if a.reviewed and why and ("OpenAI" in why or "say so" in why):
            why = None
        to = "local" if a.try_ else wanted(a); to = "private" if to == "public" and access == "private" else to; yes = to != "local"; live = None; began = time.monotonic()
        try:
            trial.check(spec)
        except trial.Bad as e:
            if yes:
                print(f"It stays on this computer, because the site keeps every answer of an experiment and this one is too large for that ({e}). Its numbers can be added there when it is over."); yes = False
        if yes and why:
            print(f"Not sent: {why}")
        def begun(d):
            nonlocal live
            if yes and not why:
                live = Answers(folder, idea, held, access=to, reviewed=a.reviewed).start()
        over = False
        try:
            d = trial.at_home(spec, engine.DATA / "tests", a.at_once, begun=begun, first=a.try_, end_=a.end, usd=a.usd); over = trial.progress(d, trial.spec_of(d))[0] >= trial.progress(d, trial.spec_of(d))[1]
        finally:
            if live:
                live.stop(over)
    except trial.Bad as e:
        sys.exit(str(e))
    except (trial.providers.LimitReached, trial.providers.Unavailable, sandbox.SandboxUnavailable) as e:
        sys.exit(f"Paused: {e}. Run the same command again to go on.")
    if a.save:
        trial.save(d, a.save)
    print("\n" + trial.printed(d) + (trial.tried(d, time.monotonic() - began) if a.try_ else "") + f"\n\nEvery call, word for word: {folder / 'test.db'}")


def program_too(a):
    """An experiment with any program, with the same site, key and choice of where it goes as runs have."""
    if a.table or a.slurm is not None or a.job is not None:
        a.share, a.publish = "local", False
    else:
        a.share = shown(a) if a.publish else wanted(a)
    show, key = a.share != "local", key_()
    if show and not key and not a.publish:
        print(f"Nothing is sent to Model Experiments: that needs a key that may start experiments, from {SITE.rstrip('/')}/account/security, in MODEL_EXPERIMENTS_KEY")
    elif show and not a.publish and (a.try_ or a.only_arm is not None or a.only_seed is not None):
        print("Nothing is sent to Model Experiments while you run only a part. To show what is there, use --publish instead of --try, --only-arm or --only-seed")
    program.main(a, engine.DATA, SITE.rstrip("/"), key if show else None)


def why_not(name):
    """Why a run must not be shown before its end, or None."""
    d = connect(engine.run_dir(name) / "world.db", readonly=True)
    try:
        who = [company(a) for a in d.execute("SELECT DISTINCT provider, model FROM agents")]
    finally:
        d.close()
    return hush(who, f"After the end: {ME} publish {name}")


NO_EMAIL = "what ran on a Claude plan can hold your email address, and it was not found on this computer, so it cannot be taken out"


def hush(who, then):
    if any(c == "claude-plan" for c, _ in who):
        return f"what ran on a Claude plan is sent only when you say so. {then}" if scrub.knows() else NO_EMAIL
    if any(c in ("openai", "azure") or re.search(r"(^|[/.])(gpt-(?!oss)|o\d|chatgpt)", m) for c, m in who):
        return f"OpenAI asks you to look through what its models wrote before you publish it. {then}"
    if any(c == "mock" for c, _ in who):
        return "the mock model is only for trying out the settings"
