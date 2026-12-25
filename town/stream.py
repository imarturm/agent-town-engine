"""Shows a town that runs on this computer at Agent Town, while it runs or after its end. What leaves this computer: the log's rows, without
your email address, name, folders and keys, and without the models' raw answers. Nothing is sent before you said yes once."""
import json, os, pathlib, re, sys, threading, time

from . import engine
from .db import TABLES, connect, fit, one
from .hub import SITE, Hub, Refused
from .site import scrub

HERE = pathlib.Path(os.environ.get("TOWN_SETTINGS") or pathlib.Path.home() / ".agent-town.json")
EVERY, PART, ROWS = 5, 1_500_000, 2000                  # seconds between two looks; characters and rows sent at once
LEFT = {"meta", "joins", "leaves", "labels", "alerts", "moments"}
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
    """Asked once, on the first run at a keyboard. The answer stays until `python -m town stream on` or `off`."""
    have = settings()
    if "stream" in have or not sys.stdin.isatty():
        return have.get("stream") is True
    if "TOWN_SITE" not in os.environ:                   # the site has no public address yet, so there is nowhere to send them
        return False
    say(f"\nShow your towns at Agent Town ({SITE}) while they run? Others can watch, talk about them and repeat them.\n"
        "They are marked as run on your own computer. Your email address, name, folders and keys are taken out first.\n"
        "You can change this at any time: python -m town stream off")
    yes = read("Stream to Agent Town? [Y/n] ").strip().lower() in ("", "y", "yes")
    if yes and not (have.get("key") or os.environ.get("TOWN_KEY")):
        key = read(f"Paste a key that may start experiments, from {SITE}/account (Enter: not now): ").strip()
        if not key:
            say("Nothing is sent. You are asked again next time.")
            return False
        settings(key=key)
    settings(stream=yes)
    return yes


def company(a):
    return [a["provider"] or "", a["model"] or ""]


class Stream:
    """One town on its way to the site."""
    def __init__(self, name, hub=None, access="public", title=None, reviewed=False):
        self.name, self.dir, self.reviewed = name, engine.run_dir(name), reviewed
        self.hub, self.access, self.title = hub or Hub(key=os.environ.get("TOWN_KEY") or settings().get("key")), access, title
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
        return f"{self.hub.site}/t/{self.at['town']}"

    def begin(self):
        if "town" in self.at:
            return
        d = connect(self.dir / "town.db", readonly=True)
        try:
            cfg = json.loads(one(d, "SELECT value FROM meta WHERE key='config'"))
            crowd = sorted({tuple(company(a)) for a in d.execute("SELECT provider, model FROM agents")})
            system = one(d, "SELECT value FROM meta WHERE key='system_prompt'")
        finally:
            d.close()
        x = cfg.get("experiment")
        said = self.hub.post("brought", **scrub.clean(dict(title=self.title or (f"{x['name']}: {x['arm']}, town {x['seed']}"[:80] if x else self.name), access=self.access, config={k: v for k, v in cfg.items() if k != "seed"}, system=system, models=[list(x) for x in crowd], reviewed=self.reviewed, experiment={k: v for k, v in x.items() if k in ("name", "arm", "seed", "question", "prediction", "change")} if x else None)))
        self.keep(dict(site=self.hub.site, town=said["name"], have={}, loose={}))

    def keep(self, at):
        self.at = at
        new = self.file.with_suffix(".new"); new.write_text(json.dumps(at)); new.replace(self.file)

    def parts(self):
        """What the site does not have yet, in pieces. Rows of one moment, so nothing refers to a row that was not there."""
        d = connect(self.dir / "town.db", readonly=True)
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
            have = self.hub.post("brought/" + self.at["town"], rows=part)["have"]
            self.keep({**self.at, "have": have, "loose": {**self.at["loose"], **{t: x[-1]["at"] for t, x in part.items() if t in LOOSE}}})
            n += sum(map(len, part.values()))
        if over:
            self.hub.post("brought/" + self.at["town"], over=True)
        return n

    def start(self, say=print):
        """Beside a running town. Whatever goes wrong here never touches the town."""
        def go():
            told = wait = None
            while not self.end.wait(wait or EVERY):
                try:
                    first = "town" not in self.at
                    self.send(); wait = None
                    if first:
                        say(f"Live at {self.link}")
                except Exception as e:
                    if str(e) != told:
                        told = str(e); say(f"Not shown at Agent Town: {told}. The town runs on.")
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
            if not self.refused:                        # a short town ends before its first part went out
                first = "town" not in self.at
                self.send(over)
                if first:
                    say(f"To see at {self.link}")
        except Exception as e:
            say(f"The last part was not sent: {e}. Send it with: python -m town publish {self.name}")


def why_not(name):
    """Why a town must not be shown while it runs, or None."""
    d = connect(engine.run_dir(name) / "town.db", readonly=True)
    try:
        who = [company(a) for a in d.execute("SELECT DISTINCT provider, model FROM agents")]
    finally:
        d.close()
    if any(c == "claude-plan" for c, _ in who):
        return "a town on a Claude plan stays on this computer"
    if any(c in ("openai", "azure") or re.search(r"(^|[/.])(gpt-(?!oss)|o\d|chatgpt)", m) for c, m in who):
        return f"OpenAI asks you to look through what its models wrote before you publish it. After the end: python -m town publish {name}"
    if any(c == "mock" for c, _ in who):
        return "a town of mock agents is only a test"
