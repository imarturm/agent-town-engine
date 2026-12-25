"""An experiment with any program: a training run, a probe, an algorithm, whatever prints numbers. It runs on your own computer or cluster:

    python -m town program FILE

The file says {question, prediction, command, arms, seeds}. The command is started once for each arm and seed, in the folder of the file. {seed}, {arm} and
the names of an arm's settings are filled in where they stand in it, and the same is in TOWN_SEED, TOWN_ARM and TOWN_SETTINGS (JSON). The program
prints a line of JSON whenever it has numbers, such as {"accuracy": 0.91}, or {"step": 100, "loss": 0.4} for a curve. The last value of each counts.
Runs with one seed are compared with each other. Everything a program prints stays here, in the folder of its run (TOWN_OUT); only the numbers can be shown.
What it saves in that folder, such as a trained model, stays here too: a run only lists its name and fingerprint, so that a later experiment can say it uses it ("uses").
This file needs nothing but Python, so it also works alone: python3 program.py FILE."""
import argparse, concurrent.futures, hashlib, json, math, os, pathlib, re, statistics, subprocess, sys, threading, time

ARMS, SEEDS, RUNS, NUMBERS, CURVES, POINTS = 12, 200, 600, 40, 12, 200      # at most
SPEC = {"name", "question", "prediction", "command", "arms", "seeds", "against", "main", "planned", "code", "models", "uses", "idea", "access", "note"}
FILL = re.compile(r"\{([\w .-]{1,60})\}")
SPARE = {"step", "seed", "arm"}
ADDRESS = r"https://(?![^/]*@)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,24}[^\s\"'<>\\]*"
OURS = {"output.txt", "run.json", "run.new"}             # what this file itself writes into the folder of a run


class Bad(ValueError):
    pass


def words(v, least, most, what):
    if not isinstance(v, str) or not least <= len(v.strip()) <= most:
        raise Bad(f"{what} needs {least:,} to {most:,} characters")
    return v.strip()


def check(spec):
    """The experiment with everything filled in, or Bad. The site checks with this too, so it says the same there."""
    if not isinstance(spec, dict) or set(spec) - SPEC:
        raise Bad("The experiment has a part that is not known" + (": " + ", ".join(sorted(set(spec) - SPEC))[:200] if isinstance(spec, dict) else ""))
    out = dict(question=words(spec.get("question"), 10, 300, "The question"))
    if spec.get("prediction") or spec.get("command"):   # only numbers from work that was over already come without one, and then nothing counts as named beforehand
        out["prediction"] = words(spec.get("prediction"), 20, 3000, "The prediction")
    elif spec.get("main"):
        raise Bad("Only an experiment with a prediction can name beforehand what decides it")
    c = spec.get("command")
    if c is not None:
        if not isinstance(c, list) or not 1 <= len(c) <= 60 or not all(isinstance(x, str) and len(x) <= 2000 for x in c):
            raise Bad('The command is a list of words, such as ["python3", "train.py", "--seed", "{seed}"]')
        out["command"] = c
    arms = spec.get("arms")
    if not isinstance(arms, dict) or not 1 <= len(arms) <= ARMS or not all(isinstance(x, dict) and len(json.dumps(x)) <= 4000 for x in arms.values()):
        raise Bad(f"arms names 1 to {ARMS} variants, each with its settings: {{\"usual\": {{}}, \"large\": {{\"width\": 512}}}}")
    out["arms"] = {words(a, 1, 60, "The name of an arm"): x for a, x in arms.items()}
    seeds = spec.get("seeds", 6); seeds = list(range(1, seeds + 1)) if type(seeds) is int and 1 <= seeds <= SEEDS else seeds
    if not isinstance(seeds, list) or not 1 <= len(seeds) <= SEEDS or not all(type(s) is int and 0 <= s < 2 ** 53 for s in seeds) or len(set(seeds)) < len(seeds):
        raise Bad(f"seeds is how many, up to {SEEDS}, or a list of different whole numbers")
    if len(seeds) * len(arms) > RUNS:
        raise Bad(f"An experiment has up to {RUNS} runs")
    out["seeds"] = seeds
    if spec.get("against"):
        if not isinstance(spec["against"], dict) or not all(x in out["arms"] for pair in spec["against"].items() for x in pair):
            raise Bad("against says which arm another one is compared with, and both must be there")
        out["against"] = spec["against"]
    if spec.get("main"):
        out.update(main=words(spec["main"], 1, 60, "The number that decides it"), planned=spec.get("planned", len(seeds)))
        if type(out["planned"]) is not int or not 1 <= out["planned"] <= SEEDS:
            raise Bad("planned is after how many seeds it is decided")
    for k, most, what in (("code", 500, "The address of the code"), ("note", 3000, "The note")):
        if spec.get(k):
            out[k] = words(spec[k], 1, most, what)
    if out.get("code") and not re.fullmatch(ADDRESS, out["code"]):
        raise Bad("code is the whole address of the code, beginning with https://")
    if spec.get("models"):
        if not isinstance(spec["models"], list) or len(spec["models"]) > 20:
            raise Bad("models names up to 20 models")
        out["models"] = [words(m, 1, 100, "The name of a model") for m in spec["models"]]
    if spec.get("uses"):                                # what every run starts from: a model, a dataset, or another experiment
        if not isinstance(spec["uses"], list) or len(spec["uses"]) > 20:
            raise Bad("uses names up to 20 things that the runs build on")
        out["uses"] = [words(u, 1, 300, "What the runs use") for u in spec["uses"]]
        if any("://" in u and not re.fullmatch(ADDRESS, u) for u in out["uses"]):
            raise Bad("An address in uses begins with https://")
    if spec.get("name"):
        if not isinstance(spec["name"], str) or not re.fullmatch(r"[a-z0-9-]{1,60}", spec["name"]):
            raise Bad("The name has small letters, digits and hyphens")
        out["name"] = spec["name"]
    return out


def real(v):
    return type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e15


def result(r, spec):
    """One run as it is kept and shown: numbers and curves, and nothing that a program printed otherwise."""
    if not isinstance(r, dict) or r.get("arm") not in spec["arms"] or r.get("seed") not in spec["seeds"] or r.get("state") not in ("ok", "failed"):
        raise Bad("A run names an arm and a seed of this experiment, and its state: ok or failed")
    ns, cs = r.get("numbers") or {}, r.get("curves") or {}
    if not isinstance(ns, dict) or len(ns) > NUMBERS or not all(isinstance(k, str) and 0 < len(k) <= 60 and real(v) for k, v in ns.items()):
        raise Bad(f"A run has up to {NUMBERS} numbers, each with a name")
    if not isinstance(cs, dict) or len(cs) > CURVES or not all(k in ns and isinstance(c, list) and len(c) <= POINTS and all(isinstance(p, list) and len(p) == 2 and real(p[0]) and real(p[1]) for p in c) for k, c in cs.items()):
        raise Bad(f"A run has up to {CURVES} curves of up to {POINTS} points")
    out = dict(arm=r["arm"], seed=r["seed"], state=r["state"], numbers=ns, curves=cs)
    if real(r.get("seconds")) and r["seconds"] >= 0:
        out["seconds"] = round(r["seconds"], 1)
    if isinstance(r.get("commit"), str) and re.fullmatch(r"[0-9a-f]{7,64}(, changed)?", r["commit"]):
        out["commit"] = r["commit"]
    for k in ("files", "made"):                         # what went in and what came out: names and fingerprints, never the files
        if isinstance(r.get(k), dict) and 0 < len(r[k]) <= 20 and all(isinstance(n, str) and re.fullmatch(r"[\w .-]{1,100}", n) and isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for n, v in r[k].items()):
            out[k] = r[k]
    return out


def gather(text):
    """(last value of each number, its curve if it came with a step) out of what a program printed."""
    ns, cs = {}, {}
    for l in text.splitlines():
        l = l.strip()
        if not l.startswith("{") or not l.endswith("}"):
            continue
        try:
            x = json.loads(l)
        except ValueError:
            continue
        for k, v in x.items() if isinstance(x, dict) else ():
            if k in SPARE or not real(v) or not 0 < len(k) <= 60 or k not in ns and len(ns) >= NUMBERS:
                continue
            ns[k] = v
            if real(x.get("step")) and (k in cs or len(cs) < CURVES):
                cs.setdefault(k, []).append([x["step"], v])
    thin = lambda c: c if len(c) <= POINTS else [c[round(i * (len(c) - 1) / (POINTS - 1))] for i in range(POINTS)]
    return ns, {k: thin(c) for k, c in cs.items() if len(c) > 1}


def made_of(folder, command):
    """What ran: the commit, if the folder is in Git, and a fingerprint of each file that the command names."""
    out, git = {}, lambda *a: subprocess.run(["git", *a], cwd=folder, capture_output=True, text=True, timeout=20)
    try:
        c = git("rev-parse", "HEAD")
        if c.returncode == 0:
            out["commit"] = c.stdout.strip() + (", changed" if git("status", "--porcelain", "--untracked-files=no").stdout.strip() else "")
    except (OSError, subprocess.SubprocessError):
        pass
    files = {}
    for w in command:
        f = folder / w                                  # only what lies in the folder itself: not the interpreter
        if len(files) < 20 and len(w) < 300 and "\0" not in w and f.is_file() and f.resolve().is_relative_to(folder.resolve()) and f.stat().st_size < 50_000_000 and re.fullmatch(r"[\w .-]{1,100}", f.name):
            files[f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
    return {**out, **({"files": files} if files else {})}


def left(d):
    """What a run saved in its folder, with a fingerprint of each file."""
    out = {}
    for f in sorted(d.iterdir()):
        if len(out) < 20 and f.name not in OURS and f.is_file() and not f.is_symlink() and re.fullmatch(r"[\w .-]{1,100}", f.name):
            with open(f, "rb") as x:
                out[f.name] = hashlib.file_digest(x, "sha256").hexdigest()
    return out


def filled(command, arm, seed, settings):
    have = {**settings, "arm": arm, "seed": seed}
    plain = lambda v: v if isinstance(v, str) else json.dumps(v)
    return [FILL.sub(lambda m: plain(have[m[1]]) if m[1] in have else m[0], w) for w in command]


def place(folder, spec, arm, seed):
    return folder / f"{list(spec['arms']).index(arm) + 1}-{re.sub(r'[^a-zA-Z0-9]+', '-', arm).strip('-')[:40]}-{seed}"


def run_one(spec, folder, here, arm, seed):
    """Start the program for one arm and seed, and keep what it prints. here: the folder it runs in."""
    d, settings = place(folder, spec, arm, seed), spec["arms"][arm]; d.mkdir(parents=True, exist_ok=True)
    command, began = filled(spec["command"], arm, seed, settings), time.monotonic(); made = made_of(here, command)
    env = {**os.environ, "TOWN_ARM": arm, "TOWN_SEED": str(seed), "TOWN_SETTINGS": json.dumps(settings), "TOWN_OUT": str(d), "PYTHONUNBUFFERED": "1"}
    with open(d / "output.txt", "wb") as out:
        try:
            code = subprocess.run(command, cwd=here, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT).returncode
        except OSError as e:
            out.write(f"It could not be started: {e}\n".encode()); code = 127
    ns, cs = gather((d / "output.txt").read_text(errors="replace"))
    r = result(dict(arm=arm, seed=seed, state="ok" if code == 0 and ns else "failed", numbers=ns, curves=cs, seconds=time.monotonic() - began, made=left(d) if code == 0 else {}, **made), spec)
    new = d / "run.new"; new.write_text(json.dumps(r, indent=1, ensure_ascii=False)); new.replace(d / "run.json")
    return r


def results(spec, folder):
    """The runs that are over, from the disk."""
    out = []
    for s in spec["seeds"]:
        for a in spec["arms"]:
            f = place(folder, spec, a, s) / "run.json"
            if f.exists():
                out.append(json.loads(f.read_text()))
    return out


def run(spec, folder, here, at_once=1, only=None, log=print, done=lambda r: None):
    """All runs that have no result yet, seed by seed, so that the arms can be compared early on. One that failed is tried again when this is called again."""
    have = {(r["arm"], r["seed"]) for r in results(spec, folder) if r["state"] == "ok"}
    todo = [(a, s) for s in spec["seeds"] for a in spec["arms"] if (a, s) not in have and (not only or (only[0] in (None, a) and only[1] in (None, s)))]
    lock = threading.Lock()
    def go(x):
        r = run_one(spec, folder, here, *x)
        with lock:
            log(f"{time.strftime('%H:%M:%S')} {x[0]}, seed {x[1]}: " + (", ".join(f"{k} {short(v)}" for k, v in list(r["numbers"].items())[:4]) if r["state"] == "ok" else f"failed, see {place(folder, spec, *x) / 'output.txt'}"), flush=True)
            done(r)
        return r
    with concurrent.futures.ThreadPoolExecutor(max(1, at_once)) as pool:
        list(pool.map(go, todo))
    return results(spec, folder)


# ---------- what the runs say ----------
CLEAR = .05


def other(spec, arm):
    """The arm that this one is compared with."""
    return (spec.get("against") or {}).get(arm, next(iter(spec["arms"])))


def sides(rs, measure):
    out = {}
    for r in rs:
        if r["state"] == "ok" and measure in r["numbers"]:
            out.setdefault(r["arm"], {})[r["seed"]] = r["numbers"][measure]
    return out


def chance(a, b):
    """(p, pairs), counted exactly over all ways to set the signs, as for towns (experiment.py). The numbers may be of any size, so they are first brought to one scale."""
    d = [b[s] - a[s] for s in a if s in b]; top = max(map(abs, d), default=0)
    d = [round(10_000 * x / top) if top else 0 for x in d]; ways = {0: 1}
    for x in d:
        new = {}
        for total, n in ways.items():
            for t in (total + x, total - x):
                new[t] = new.get(t, 0) + n
        ways = new
    return (sum(n for t, n in ways.items() if abs(t) >= abs(sum(d))) / 2 ** len(d) if d else None), len(d)


def effect(a, b):
    """(median difference, low, high) of the pairs. In at least 95 of 100 such experiments the true median lies between the two. Below 6 pairs there is no such range."""
    d = sorted(b[s] - a[s] for s in a if s in b)
    if not d:
        return None, None, None
    k, tail = 0, 1
    while 2 * tail / 2 ** len(d) <= .05:
        k += 1; tail += math.comb(len(d), k)
    return statistics.median(d), *((d[k - 1], d[-k]) if k else (None, None))


def measures(spec, rs):
    """Every number, the one that decides it first."""
    names = list(dict.fromkeys(k for r in rs if r["state"] == "ok" for k in r["numbers"]))
    return sorted(names, key=lambda m: m != spec.get("main"))


def verdict(spec, rs, measure, arm):
    """What the runs say about one number of one arm: in how many seeds it was higher, and whether chance explains that. One that was named beforehand is decided on the
    first so many seeds, so nobody can stop when it looks good. Any other was picked out of all numbers and must beat what luck does among so many."""
    base = other(spec, arm); by = sides(rs, measure); a, b = by.get(base, {}), by.get(arm, {}); both = [s for s in spec["seeds"] if s in a and s in b]
    d = [b[s] - a[s] for s in both]; p, n = chance(a, b); named = spec.get("main") == measure; planned = spec.get("planned") or 0
    if named:
        first = both[:planned]; q = chance({s: a[s] for s in first}, {s: b[s] for s in first})[0] if len(first) == planned else None
        line = CLEAR / max(1, sum(other(spec, x) != x for x in spec["arms"]))
        held = "none" if not n else "few" if q is None else "clear" if q <= line and p <= line else "maybe" if p < CLEAR else "unclear"
    else:
        held = "none" if not n else "few" if n < 6 else "clear" if p < CLEAR / max(1, len(measures(spec, rs))) else "maybe" if p < CLEAR else "unclear"
    by_, low, high = effect(a, b)
    return dict(measure=measure, arm=arm, against=base, pairs=n, higher=sum(x > 0 for x in d), lower=sum(x < 0 for x in d), p=p, held=held, named=named, planned=planned if named else None, by=by_, low=low, high=high)


def short(v):
    return "-" if v is None else f"{v:,}" if isinstance(v, int) else f"{v:.4g}"


def printed(spec, rs):
    ok = [r for r in rs if r["state"] == "ok"]; out = [spec["question"], f"Predicted: {spec.get('prediction') or 'nothing was written down'}", ""]
    for m in measures(spec, rs):
        out.append(m + (", which decides it" if m == spec.get("main") else ""))
        for a in spec["arms"]:
            v = list(sides(rs, m).get(a, {}).values()); x = verdict(spec, rs, m, a) if a != other(spec, a) else None
            out.append(f"  {a}: {short(statistics.median(v))} ({short(min(v))} to {short(max(v))}), {len(v)} runs" + (f", p={x['p']:.2g} against {x['against']}{', clear' if x['held'] == 'clear' else ''}" if x and x["pairs"] else "") if v else f"  {a}: no run yet")
    return "\n".join([*out, "", f"{len(ok)} of {len(spec['arms']) * len(spec['seeds'])} runs are finished" + (f", {len(rs) - len(ok)} failed" if len(rs) > len(ok) else "") + ". Each number is the median run (lowest to highest)."])


# ---------- showing them ----------
class Sender:
    """The runs on their way to the site: post(path, **body). Each run goes once; one that did not get through goes with the next."""
    def __init__(self, folder, spec, post, site, idea=None, access="public"):
        self.folder, self.spec, self.post, self.site, self.more, self.file, self.told = folder, spec, post, site, dict(idea=idea, access=access), folder / "sent.json", False
        have = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.at = have if have.get("site") == site else {}

    @property
    def link(self):
        return f"{self.site}/experiments/{self.at['name']}"

    def begin(self):
        """Before the first run ends, so that the site has the prediction before any result."""
        if "name" not in self.at:
            self.keep(dict(site=self.site, name=self.post("programs", program=self.spec, **self.more)["name"], sent={}))

    def keep(self, at):
        self.at = at; new = self.file.with_suffix(".new"); new.write_text(json.dumps(at)); new.replace(self.file)

    def send(self, over=False):
        self.begin(); new = [r for r in results(self.spec, self.folder) if self.at["sent"].get(f"{r['arm']}/{r['seed']}") != r["state"]]
        for i in range(0, len(new), 20):
            part = new[i:i + 20]; self.post("programs/" + self.at["name"], runs=part)
            self.keep({**self.at, "sent": {**self.at["sent"], **{f"{r['arm']}/{r['seed']}": r["state"] for r in part}}})
        if over:
            self.post("programs/" + self.at["name"], over=True)

    def quietly(self, over=False, log=print):
        """Whatever goes wrong here never stops a run."""
        try:
            first = "name" not in self.at; self.send(over)
            if first or over:
                log(f"To see at {self.link}", flush=True)
        except Exception as e:
            if not self.told or over:
                self.told = True; log(f"Not shown at Agent Town: {e}. The runs go on, and the same command sends them later.", flush=True)


def poster(site, key):
    """post(path, **body) for this file on its own, without the rest of the engine."""
    import urllib.error, urllib.request
    if not site.startswith(("https://", "http://127.0.0.1:", "http://localhost:")):
        raise Bad("a key is only sent over https")
    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a):
            return None
    def post(path, **body):
        r = urllib.request.Request(f"{site}/api/{path}", json.dumps({k: v for k, v in body.items() if v is not None}).encode(), {"Content-Type": "application/json", "Authorization": "Bearer " + key}, method="POST")
        try:
            with urllib.request.build_opener(Stay).open(r, timeout=60) as x:
                return json.load(x)
        except urllib.error.HTTPError as e:
            try:
                said = json.loads(e.read())["error"]
            except (ValueError, KeyError, TypeError):
                said = f"the site answered {e.code}"
            raise RuntimeError(said) from None
    return post


def options(p):
    p.add_argument("file"); p.add_argument("--at-once", type=int, default=1, help="how many runs side by side")
    p.add_argument("--only-arm", help="run this arm alone, for a job on a cluster"); p.add_argument("--only-seed", type=int, help="run this seed alone")
    p.add_argument("--private", action="store_true", help="only you can open it at Agent Town"); p.add_argument("--no-stream", action="store_true", help="send nothing")
    p.add_argument("--table", action="store_true", help="run nothing, only print what is there")


def main(a, data=None, site=None, key=None):
    file = pathlib.Path(a.file).resolve()
    try:
        raw = json.loads(file.read_text())
        if not isinstance(raw, dict):
            raise Bad("The file holds one JSON object")
        idea, access = raw.pop("idea", None), raw.pop("access", None); spec = check(raw)
        if "command" not in spec:
            raise Bad('The file needs a command, such as ["python3", "train.py", "--seed", "{seed}"]')
        name = spec.setdefault("name", re.sub(r"[^a-z0-9]+", "-", spec["question"].lower()).strip("-")[:50].strip("-") or "program")
        folder = pathlib.Path(data or file.parent / "data") / "programs" / name; f = folder / "experiment.json"
        if f.exists() and json.loads(f.read_text()) != spec:
            raise Bad(f"There is another experiment with the name {name}, or this one was changed after it began. Give it a new name")
        if a.table:
            return print(printed(spec, results(spec, folder)))
        folder.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps(spec, indent=1, ensure_ascii=False))
        only = (a.only_arm, a.only_seed) if a.only_arm is not None or a.only_seed is not None else None
        if only and (only[0] not in (None, *spec["arms"]) or only[1] not in (None, *spec["seeds"])):
            raise Bad("There is no such arm or seed")
        live = Sender(folder, spec, poster(site, key), site, idea, "private" if a.private or access == "private" else "public") if key and site and not a.no_stream and not only else None
        if live:
            live.quietly()
        rs = run(spec, folder, file.parent, a.at_once, only, done=lambda r: live and live.quietly())
        if live:
            live.quietly(over=len([r for r in rs if r["state"] == "ok"]) == len(spec["arms"]) * len(spec["seeds"]))
    except (Bad, OSError, ValueError) as e:
        sys.exit(str(e))
    print("\n" + printed(spec, rs) + f"\n\nWhat each run printed: {folder}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run a program once for each variant and seed, and compare what comes out."); options(ap)
    main(ap.parse_args(), site=os.environ.get("TOWN_SITE", "").rstrip("/"), key=os.environ.get("TOWN_KEY"))
