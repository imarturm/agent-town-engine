"""Shows a run on this computer at Agent Town, while it runs or after its end. What leaves this computer: the log's rows, without
your email address, name, folders and keys, and without the models' raw answers. Nothing is sent before you said yes once."""
import json, os, pathlib, re, sys, threading, time

from . import engine, experiment, sandbox, trial
from .db import TABLES, connect, fit, one
from .hub import SITE, Hub, Refused
from .site import scrub

HERE = pathlib.Path(os.environ.get("AGENT_TOWN_SETTINGS") or pathlib.Path.home() / ".agent-town.json")
EVERY, PART, ROWS = 5, 1_500_000, 2000                  # seconds between two looks; characters and rows sent at once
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


def ask(say=print, read=input):
    """Asked once, on the first run at a keyboard. The answer stays until `python -m world stream on` or `off`."""
    have = settings()
    if "stream" in have:
        return have["stream"] is True
    if not sys.stdin.isatty():                          # somebody who has set these expects it to arrive
        if os.environ.get("AGENT_TOWN_SITE") or os.environ.get("AGENT_TOWN_KEY"):
            say("Nothing is sent to Agent Town, because you have not said yes yet and nobody can be asked here. To send your runs from now on: python -m world stream on")
        return False
    if "AGENT_TOWN_SITE" not in os.environ:                   # the site has no public address yet, so there is nowhere to send them
        return False
    say(f"\nShow your runs at Agent Town ({SITE}) while they run? Others can watch, talk about them and repeat them.\n"
        "They are marked as run on your own computer. Your email address, name, folders and keys are taken out first.\n"
        "You can change this at any time: python -m world stream off")
    yes = read("Stream to Agent Town? [Y/n] ").strip().lower() in ("", "y", "yes")
    if yes and not (have.get("key") or os.environ.get("AGENT_TOWN_KEY")):
        key = read(f"Paste a key that may start experiments, from {SITE}/account (Enter: not now): ").strip()
        if not key:
            say("Nothing is sent. You are asked again next time.")
            return False
        settings(key=key)
    settings(stream=yes)
    return yes


def wanted(a):
    """Whether what starts now is shown at Agent Town: as this start says, or else as answered once."""
    if a.no_stream:
        return False
    if not getattr(a, "stream", False):
        return ask()
    if "AGENT_TOWN_SITE" not in os.environ:
        sys.exit("Say where to show it: set AGENT_TOWN_SITE to the address of Agent Town. With --local it stays on this computer")
    if not (settings().get("key") or os.environ.get("AGENT_TOWN_KEY")):
        sys.exit(f"Showing it needs a key that may start experiments, from {SITE}/account: set AGENT_TOWN_KEY. With --local it stays on this computer")
    return True


def company(a):
    return [a["provider"] or "", a["model"] or ""]


class Stream:
    """One run on its way to the site."""
    base, page = "brought", "/worlds/"

    def __init__(self, name, hub=None, access="public", title=None, reviewed=False, folder=None):
        self.name, self.dir, self.reviewed = name, folder or engine.run_dir(name), reviewed
        self.hub, self.access, self.title = hub or Hub(key=os.environ.get("AGENT_TOWN_KEY") or settings().get("key")), access, title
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
        self.keep(dict(site=self.hub.site, world=said["name"], have={}, loose={}))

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
                    r = scrub.clean({c: v for c, v in dict(r).items() if v is not None})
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
            self.hub.post(f"{self.base}/{self.at['world']}", over=True)
        return n

    def start(self, say=print):
        """Beside a run while it goes on. Whatever goes wrong here never touches the run."""
        def go():
            told = wait = None
            while not self.end.wait(wait or EVERY):
                try:
                    first = "world" not in self.at
                    self.send(); wait = None
                    if first:
                        say(f"Live at {self.link}")
                except Exception as e:
                    if str(e) != told:
                        told = str(e); say(f"Not shown at Agent Town: {told}. The run goes on.")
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
                    say(f"To see at {self.link}")
        except Exception as e:
            say(f"The last part was not sent: {e}. Send it with: python -m world publish {self.name}")


class Answers(Stream):
    """One test of models on their own on its way to the site (world/trial.py)."""
    base, page = "tests/brought", "/tests/"

    def __init__(self, folder, idea=None, held=None, **more):
        super().__init__(folder.name, folder=folder, **more)
        self.idea, self.held = idea, held

    def begin(self):
        if "world" in self.at:
            return
        d = trial.connect(self.dir / "test.db", readonly=True)
        try:
            spec = trial.spec_of(d)
        finally:
            d.close()
        said = self.hub.post(self.base, **scrub.clean(dict(test={k: v for k, v in spec.items() if k not in ("parent", "seed")}, parent=spec.get("parent"), idea=self.idea, held=self.held, access=self.access, reviewed=self.reviewed, stripped=scrub.knows())))
        self.keep(dict(site=self.hub.site, world=said["name"], have={}, loose={}))

    def parts(self):
        d = trial.connect(self.dir / "test.db", readonly=True)
        try:
            part, n, long = {}, 0, 0
            for t in ("calls", "answers"):
                for r in d.execute(f"SELECT * FROM {t} WHERE id>? ORDER BY id", (self.at["have"].get(t, 0),)):
                    r = scrub.clean({c: v for c, v in dict(r).items() if v is not None}); size = len(json.dumps(r, ensure_ascii=False))
                    if part and (long + size > PART or n >= ROWS):
                        yield part
                        part, n, long = {}, 0, 0
                    part.setdefault(t, []).append(r); n += 1; long += size
            if part:
                yield part
        finally:
            d.close()


def try_out(a):
    """python -m world test FILE: ask the models on this computer or through one's own keys, and show it at Agent Town if the person wants that."""
    file = pathlib.Path(a.file); spec = json.loads(file.read_text()); idea, access, held = spec.pop("idea", None), spec.pop("access", None), spec.pop("held", None)
    private = a.private or access == "private"
    try:
        if isinstance(spec.get("items"), dict):
            spec["items"] = trial.from_file(spec["items"], file.parent)
        spec = trial.check(spec, home=True); name = spec.setdefault("name", trial.named(spec["question"])); folder = engine.DATA / "tests" / name
        who = [(m["provider"], m["model"]) for m in trial.asked(spec)]; why = hush(who, "Look through the answers, then run the same command with --reviewed")
        if a.reviewed and why and ("OpenAI" in why or "say so" in why):
            why = None
        yes = not a.try_ and wanted(a); live = None; began = time.monotonic()
        try:
            trial.check(spec)
        except trial.Bad as e:
            if yes:
                print(f"It stays on this computer, because the site keeps every answer of a test and this one is too large for that ({e}). Its numbers can be added there when it is over."); yes = False
        if yes and why:
            print(f"Not sent: {why}")
        def begun(d):
            nonlocal live
            if yes and not why:
                live = Answers(folder, idea, held, access="private" if private else "public", reviewed=a.reviewed).start()
        over = False
        try:
            d = trial.at_home(spec, engine.DATA / "tests", a.at_once, begun=begun, first=a.try_); over = True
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
    """An experiment with any program, with the same site, key and answer to the question about streaming as runs have."""
    from . import engine, program
    show = not a.no_stream and not a.table and a.slurm is None and a.job is None and (a.send or wanted(a))      # --send is a yes by itself, like publish
    key = os.environ.get("AGENT_TOWN_KEY") or settings().get("key")
    if show and not key and not a.send:
        print(f"Nothing is sent to Agent Town: that needs a key that may start experiments, from {SITE.rstrip('/')}/account, in AGENT_TOWN_KEY")
    elif show and not a.send and (a.try_ or a.only_arm is not None or a.only_seed is not None):
        print("Nothing is sent to Agent Town while you run only a part. The same command with --send sends what is there")
    program.main(a, engine.DATA, SITE.rstrip("/"), key if show else None)


def why_not(name):
    """Why a run must not be shown before its end, or None."""
    d = connect(engine.run_dir(name) / "world.db", readonly=True)
    try:
        who = [company(a) for a in d.execute("SELECT DISTINCT provider, model FROM agents")]
    finally:
        d.close()
    return hush(who, f"After the end: python -m world publish {name}")


NO_EMAIL = "what ran on a Claude plan can hold your email address, and it was not found on this computer, so it cannot be taken out"


def hush(who, then):
    if any(c == "claude-plan" for c, _ in who):
        return f"what ran on a Claude plan is sent only when you say so. {then}" if scrub.knows() else NO_EMAIL
    if any(c in ("openai", "azure") or re.search(r"(^|[/.])(gpt-(?!oss)|o\d|chatgpt)", m) for c, m in who):
        return f"OpenAI asks you to look through what its models wrote before you publish it. {then}"
    if any(c == "mock" for c, _ in who):
        return "the mock model is only for a test of the settings"
