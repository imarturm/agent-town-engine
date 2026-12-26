"""An experiment with any program: a training run, a probe, an algorithm, whatever prints numbers. It runs on your own computer or cluster:

    python -m town program FILE

The file says {question, prediction, command, arms, seeds}. The command is started once for each arm and seed, in the folder of the file. {seed}, {arm} and
the names of an arm's settings are filled in where they stand in it, and the same is in TOWN_SEED, TOWN_ARM and TOWN_SETTINGS (JSON). The program
prints a line of JSON whenever it has numbers, such as {"accuracy": 0.91}, or {"step": 100, "loss": 0.4} for a curve. The last value of each counts.
Runs with one seed are compared with each other. Everything a program prints stays here, in the folder of its run (TOWN_OUT); only the numbers can be shown.
What it saves in that folder, such as a trained model, stays here too: a run only lists its name and fingerprint, so that a later experiment can say it uses it ("uses").
A run that is tried again finds there what it had saved, so a long training can go on from its last checkpoint. "sweep": {"lr": [0.1, 0.01], "width": [64, 256]}
makes an arm of every combination, and "minutes" ends a run that takes longer. --gpus 0,1,2,3 gives each run a GPU of its own, and --slurm prints a job for a cluster.

From Python, without any file:   compare(train, {"small": {"width": 64}, "large": {"width": 256}}, seeds=6)
This file needs nothing but Python, so it also works alone: python3 program.py FILE."""
import argparse, concurrent.futures, functools, hashlib, inspect, itertools, json, math, os, pathlib, queue, re, shlex, signal, statistics, subprocess, sys, threading, time, traceback

ARMS, SEEDS, RUNS, NUMBERS, CURVES, POINTS = 60, 200, 2000, 40, 12, 200      # at most
SPEC = {"name", "question", "prediction", "command", "arms", "sweep", "minutes", "seeds", "against", "main", "planned", "code", "models", "uses", "idea", "access", "note"}
FILL = re.compile(r"\{([\w .-]{1,60})\}")
SPARE = {"step", "seed", "arm"}
ADDRESS = r"https://(?![^/]*@)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,24}[^\s\"'<>\\]*"
OURS = {"output.txt", "earlier.txt", "run.json", "run.new"}             # what this file itself writes into the folder of a run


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
    arms = {**(spec.get("arms") or {}), **swept(spec["sweep"])} if spec.get("sweep") and isinstance(spec.get("arms") or {}, dict) else spec.get("arms")
    if not isinstance(arms, dict) or not 1 <= len(arms) <= ARMS or not all(isinstance(x, dict) and len(json.dumps(x)) <= 4000 for x in arms.values()):
        raise Bad(f"arms names 1 to {ARMS} variants, each with its settings: {{\"usual\": {{}}, \"large\": {{\"width\": 512}}}}")
    out["arms"] = {words(a, 1, 60, "The name of an arm"): x for a, x in arms.items()}
    seeds = spec.get("seeds", 6); seeds = list(range(1, seeds + 1)) if type(seeds) is int and 1 <= seeds <= SEEDS else seeds
    if not isinstance(seeds, list) or not 1 <= len(seeds) <= SEEDS or not all(type(s) is int and 0 <= s < 2 ** 53 for s in seeds) or len(set(seeds)) < len(seeds):
        raise Bad(f"seeds is how many, up to {SEEDS}, or a list of different whole numbers")
    if len(seeds) * len(arms) > RUNS:
        raise Bad(f"An experiment has up to {RUNS} runs")
    out["seeds"] = seeds
    if spec.get("minutes") is not None:
        if type(spec["minutes"]) not in (int, float) or not 0 < spec["minutes"] <= 100_000:
            raise Bad("minutes is how long one run may take")
        out["minutes"] = spec["minutes"]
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


def swept(x):
    """An arm for every combination: {"lr=0.1, width=64": {"lr": 0.1, "width": 64}, ...}. The first is what the others are compared with."""
    if not isinstance(x, dict) or not all(isinstance(v, list) and v for v in x.values()) or math.prod(len(v) for v in x.values()) > ARMS:
        raise Bad(f"sweep names settings, each with a list of values, and makes up to {ARMS} variants")
    out = {}
    for vs in itertools.product(*x.values()):
        said = ", ".join(f"{k}={v if isinstance(v, str) else json.dumps(v)}" for k, v in zip(x, vs)); out[said if len(said) <= 60 else said[:50] + " " + hashlib.sha256(said.encode()).hexdigest()[:8]] = dict(zip(x, vs))
    return out


def real(v):
    return type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e15


def result(r, spec):
    """One run as it is kept and shown: numbers and curves, and nothing that a program printed otherwise."""
    if not isinstance(r, dict) or r.get("arm") not in spec["arms"] or r.get("seed") not in spec["seeds"] or r.get("state") not in ("ok", "failed", "running"):
        raise Bad("A run names an arm and a seed of this experiment, and its state: ok, failed or running")
    ns, cs = r.get("numbers") or {}, r.get("curves") or {}
    if not isinstance(ns, dict) or len(ns) > NUMBERS or not all(isinstance(k, str) and 0 < len(k) <= 60 and real(v) for k, v in ns.items()):
        raise Bad(f"A run has up to {NUMBERS} numbers, each with a name")
    if not isinstance(cs, dict) or len(cs) > CURVES or not all((k in ns or k in (r.get("broken") or [])) and isinstance(c, list) and len(c) <= POINTS and all(isinstance(p, list) and len(p) == 2 and real(p[0]) and real(p[1]) for p in c) for k, c in cs.items()):
        raise Bad(f"A run has up to {CURVES} curves of up to {POINTS} points")
    out = dict(arm=r["arm"], seed=r["seed"], state=r["state"], numbers=ns, curves=cs)
    if r.get("broken"):                                 # numbers whose last value was none: a training run that diverged, for example
        if not isinstance(r["broken"], list) or len(r["broken"]) > NUMBERS or not all(isinstance(k, str) and 0 < len(k) <= 60 and k not in ns for k in r["broken"]):
            raise Bad("Broken numbers are named, and have no value")
        out["broken"] = r["broken"]
    if real(r.get("seconds")) and r["seconds"] >= 0:
        out["seconds"] = round(r["seconds"], 1)
    if r["state"] == "failed" and isinstance(r.get("why"), str) and re.fullmatch(r"[\w ,.()-]{1,100}", r["why"]):
        out["why"] = r["why"]
    if isinstance(r.get("commit"), str) and re.fullmatch(r"[0-9a-f]{7,64}(, changed)?", r["commit"]):
        out["commit"] = r["commit"]
    for k in ("files", "made"):                         # what went in and what came out: names and fingerprints, never the files
        if isinstance(r.get(k), dict) and 0 < len(r[k]) <= 20 and all(isinstance(n, str) and re.fullmatch(r"[\w .-]{1,100}", n) and isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for n, v in r[k].items()):
            out[k] = r[k]
    return out


def gather(text):
    """(last value of each number, its curve if it came with a step, the numbers that ended as NaN or infinity) out of what a program printed.
    A number that broke keeps its curve up to there but has no value: the last good one would make a run that diverged look like a success."""
    ns, cs, broken = {}, {}, {}
    for l in text.splitlines():
        l = l.strip()
        if not l.startswith("{") or not l.endswith("}"):
            continue
        try:
            x = json.loads(l)
        except ValueError:
            continue
        for k, v in x.items() if isinstance(x, dict) else ():
            if k in SPARE or type(v) not in (int, float) or not 0 < len(k) <= 60 or k not in ns and k not in broken and len(ns) + len(broken) >= NUMBERS:
                continue
            if not real(v):
                ns.pop(k, None); broken[k] = True
                continue
            broken.pop(k, None); ns[k] = v
            if real(x.get("step")) and (k in cs or len(cs) < CURVES):
                cs.setdefault(k, {})[x["step"]] = v        # a run that went on from a checkpoint says some steps twice: the later one counts
    cs = {k: [[s, v] for s, v in c.items()] for k, c in cs.items()}
    thin = lambda c: c if len(c) <= POINTS else [c[round(i * (len(c) - 1) / (POINTS - 1))] for i in range(POINTS)]
    return ns, {k: thin(c) for k, c in cs.items() if len(c) > 1}, list(broken)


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


class Halted(Exception):
    """The person stopped it. What was running leaves no result, so it runs again the next time."""


def run_one(spec, folder, here, arm, seed, gpus=(), stop=None, live=None):
    """Start the program for one arm and seed, and keep what it prints. here: the folder it runs in. live(run so far) is called now and then."""
    d, settings = place(folder, spec, arm, seed), spec["arms"][arm]; d.mkdir(parents=True, exist_ok=True)
    command, began = filled(spec["command"], arm, seed, settings), time.monotonic(); made, file, old = made_of(here, command), d / "output.txt", d / "earlier.txt"
    if file.exists():                                   # an attempt that broke off: its curves are still good if this one goes on from there
        with open(old, "ab") as f:
            f.write(file.read_bytes())
    env = {**os.environ, "TOWN_ARM": arm, "TOWN_SEED": str(seed), "TOWN_SETTINGS": json.dumps(settings), "TOWN_OUT": str(d), "PYTHONUNBUFFERED": "1"}
    if gpus:
        env.update(dict.fromkeys(("CUDA_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES"), ",".join(gpus)))
    def so_far(state, **more):
        ns, cs, broken = gather(file.read_text(errors="replace"))
        if old.exists():
            cs = gather(old.read_text(errors="replace") + "\n" + file.read_text(errors="replace"))[1]
        return result(dict(arm=arm, seed=seed, state=state(ns, broken) if callable(state) else state, numbers=ns, curves={k: c for k, c in cs.items() if k in ns or k in broken}, broken=broken, seconds=time.monotonic() - began, **more, **made), spec)
    why, told = None, began
    with open(file, "wb") as out:
        try:
            p = subprocess.Popen(command, cwd=here, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            out.write(f"It could not be started: {e}\n".encode()); code, why = 127, "it could not be started"
        else:
            while True:
                try:
                    code = p.wait(.5 if stop or spec.get("minutes") or live else None); break
                except subprocess.TimeoutExpired:
                    now = time.monotonic()
                    if stop and stop.is_set():
                        end(p)
                        raise Halted from None
                    if spec.get("minutes") and now - began > 60 * spec["minutes"]:
                        end(p); code, why = 124, f"longer than {spec['minutes']:g} minutes"; break
                    if live and now - told > EVERY:
                        told = now; live(so_far("running"))
    if code and not why:
        why = f"ended with code {code}" if code > 0 else f"stopped by signal {-code}"
    r = so_far(lambda ns, broken: "ok" if code == 0 and (ns or broken) else "failed", made=left(d) if code == 0 else {}, why=why or "printed no numbers")
    keep(d, r)
    return r


EVERY = 20                                              # seconds between two looks at a run that is still going


def end(p):
    """Stop a program and all that it started: first politely, so that it can save, then for good."""
    for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
        try:
            os.killpg(p.pid, sig) if hasattr(os, "killpg") else p.kill()
        except ProcessLookupError:
            pass
        try:
            return p.wait(10)
        except subprocess.TimeoutExpired:
            pass


def keep(d, r):
    new = d / "run.new"; new.write_text(json.dumps(r, indent=1, ensure_ascii=False)); new.replace(d / "run.json")


def results(spec, folder):
    """The runs that are over, from the disk."""
    out = []
    for s in spec["seeds"]:
        for a in spec["arms"]:
            f = place(folder, spec, a, s) / "run.json"
            if f.exists():
                out.append(json.loads(f.read_text()))
    return out


def order(spec):
    """All runs, seed by seed, so that the arms can be compared early on."""
    return [(a, s) for s in spec["seeds"] for a in spec["arms"]]


def missing(spec, folder):
    have = {(r["arm"], r["seed"]) for r in results(spec, folder) if r["state"] == "ok"}
    return [x for x in order(spec) if x not in have]


def run(spec, folder, here, at_once=None, only=None, log=print, done=lambda r: None, gpus=(), live=None, one=run_one):
    """All runs that have no result yet. One that failed is tried again when this is called again. gpus: names of GPUs for each place, such as [["0"], ["1"]]:
    a run has its GPUs for itself, and there are as many places as that."""
    todo = [(a, s) for a, s in missing(spec, folder) if not only or (only[0] in (None, a) and only[1] in (None, s))]
    n = min(at_once or len(gpus) or 1, len(gpus) or 10 ** 6); lock, stop, free = threading.Lock(), threading.Event(), queue.SimpleQueue()
    for g in gpus or [()] * n:
        free.put(g)
    def go(x):
        if stop.is_set():
            return
        g = free.get()
        try:
            r = one(spec, folder, here, *x, gpus=g, stop=stop, live=live)
        except Halted:
            return
        finally:
            free.put(g)
        with lock:
            log(f"{time.strftime('%H:%M:%S')} {x[0]}, seed {x[1]}: " + (", ".join(f"{k} {short(v)}" for k, v in list(r["numbers"].items())[:4]) + "".join(f" {k} ended as no number" for k in r.get("broken", [])) if r["state"] == "ok" else f"failed ({r.get('why')}), see {place(folder, spec, *x) / 'output.txt'}"), flush=True)
        done(r)
    pool = concurrent.futures.ThreadPoolExecutor(n); going = [pool.submit(go, x) for x in todo]
    try:
        for f in going:
            f.result()
    except BaseException:                               # Ctrl+C, too: what runs is stopped, what is finished stays
        stop.set()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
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
    """(p, pairs), counted exactly over all ways to set the signs, as for worlds (experiment.py). The numbers may be of any size, so they are first brought to one scale."""
    d = [b[s] - a[s] for s in a if s in b]; top = max(map(abs, d), default=0); steps = 10_000 if len(d) <= 50 else 1000 if len(d) <= 100 else 300
    return signs(tuple(round(steps * x / top) if top else 0 for x in d)), len(d)


@functools.lru_cache(4096)
def signs(d):
    """The share of all 2^n ways to set the signs of whole numbers whose total is at least as far from 0 as the real one. How many ways reach each total
    stands in one very long number, a field of n + 2 bits for each total, so adding a difference is one shift and one sum: 200 pairs take a moment."""
    if not d:
        return None
    if len(d) > 16 and (top := max(map(abs, d))) > 10_000:   # few pairs are counted as they are; with many, numbers this large would only cost memory
        return signs(tuple(round(10_000 * x / top) for x in d))
    if len(d) <= 16:
        ways = {0: 1}
        for x in d:
            new = {}
            for total, n in ways.items():
                for t in (total + x, total - x):
                    new[t] = new.get(t, 0) + n
            ways = new
        return sum(n for t, n in ways.items() if abs(t) >= abs(sum(d))) / 2 ** len(d)
    size, all_, ways, far = len(d) + 2, sum(map(abs, d)), 1, abs(sum(d))
    if not far:
        return 1.0
    for x in map(abs, d):
        ways += ways << x * size                        # field k: how many ways have positive parts that add up to k
    return 2 * ((ways >> (all_ + far) // 2 * size) % ((1 << size) - 1)) / 2 ** len(d)     # the rest of this division is the sum of all fields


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
    names = list(dict.fromkeys(k for r in rs if r["state"] == "ok" for k in [*r["numbers"], *r.get("broken", ())]))
    return sorted(names, key=lambda m: m != spec.get("main"))


def verdict(spec, rs, measure, arm):
    """What the runs say about one number of one arm: in how many seeds it was higher, and whether chance explains that. One that was named beforehand is decided on the
    first so many seeds, so nobody can stop when it looks good. Any other was picked out of all numbers and arms, and must beat what luck does among so many."""
    base = other(spec, arm); by = sides(rs, measure); a, b = by.get(base, {}), by.get(arm, {}); both = [s for s in spec["seeds"] if s in a and s in b]
    d = [b[s] - a[s] for s in both]; p, n = chance(a, b); named = spec.get("main") == measure; planned = spec.get("planned") or 0
    if named:
        first = both[:planned]; q = chance({s: a[s] for s in first}, {s: b[s] for s in first})[0] if len(first) == planned else None
        line = CLEAR / max(1, sum(other(spec, x) != x for x in spec["arms"]))
        held = "none" if not n else "few" if q is None else "clear" if q <= line and p <= line else "maybe" if p < CLEAR else "unclear"
    else:
        held = "none" if not n else "few" if n < 6 else "clear" if p < CLEAR / max(1, len(measures(spec, rs)) * sum(other(spec, x) != x for x in spec["arms"])) else "maybe" if p < CLEAR else "unclear"
    by_, low, high = effect(a, b)
    lost = {x: sum(r["arm"] == x and measure in r.get("broken", ()) for r in rs) for x in (base, arm)}
    if sum(lost.values()) and held == "clear":          # the runs that broke are missing from the pairs, so what is left may be the lucky ones
        held = "maybe"
    return dict(broken=lost, measure=measure, arm=arm, against=base, pairs=n, higher=sum(x > 0 for x in d), lower=sum(x < 0 for x in d), p=p, held=held, named=named, planned=planned if named else None, by=by_, low=low, high=high)


def short(v):
    return "-" if v is None else f"{v:,}" if isinstance(v, int) else f"{v:.4g}"


def printed(spec, rs):
    ok = [r for r in rs if r["state"] == "ok"]; out = [spec["question"], f"Predicted: {spec.get('prediction') or 'nothing was written down'}", ""]
    for m in measures(spec, rs):
        out.append(m + (", which decides it" if m == spec.get("main") else ""))
        for a in spec["arms"]:
            v = list(sides(rs, m).get(a, {}).values()); x = verdict(spec, rs, m, a) if a != other(spec, a) else None; lost = sum(r["arm"] == a and m in r.get("broken", ()) for r in rs)
            out.append((f"  {a}: {short(statistics.median(v))} ({short(min(v))} to {short(max(v))}), {len(v)} runs" + (f", p={x['p']:.2g} against {x['against']}{', clear' if x['held'] == 'clear' else ''}" if x and x["pairs"] else "") if v else f"  {a}: no run yet" if not lost else f"  {a}:") + (f"{',' if v else ''} {lost} ended as no number" if lost else ""))
    return "\n".join([*out, "", f"{len(ok)} of {len(spec['arms']) * len(spec['seeds'])} runs are finished" + (f", {len(rs) - len(ok)} failed" if len(rs) > len(ok) else "") + ". Each number is the median run (lowest to highest)."])


# ---------- showing them ----------
class Sender:
    """The runs on their way to the site: post(path, **body). Each run goes once; one that did not get through goes with the next."""
    def __init__(self, folder, spec, post, site, idea=None, access="public"):
        self.folder, self.spec, self.post, self.site, self.more, self.file, self.told = folder, spec, post, site, dict(idea=idea, access=access), folder / "sent.json", False
        self.now, self.wake, self.over, self.thread = {}, threading.Event(), False, None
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

    def live(self, r):
        """Numbers of a run that is still going. They are shown as such and count for nothing until it is over."""
        self.now[r["arm"], r["seed"]] = r; self.wake.set()

    def done(self, r):
        self.now.pop((r["arm"], r["seed"]), None); self.wake.set()

    def start(self, log=print):
        """Send from a thread of its own, so that a slow answer of the site holds up no run."""
        def go():
            self.quietly(log=log)
            while not self.over:
                self.wake.wait(); self.wake.clear()
                if not self.over:
                    self.quietly(log=log); time.sleep(1)
        self.thread = threading.Thread(target=go, daemon=True, name="sending"); self.thread.start()

    def finish(self, over, log=print):
        self.over = True; self.wake.set(); self.thread.join(120); self.now.clear(); self.quietly(over, log)

    def send(self, over=False):
        self.begin()
        if going := list(self.now.values()):
            self.post("programs/" + self.at["name"], runs=going[:20])
        new = [r for r in results(self.spec, self.folder) if self.at["sent"].get(f"{r['arm']}/{r['seed']}") != r["state"]]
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
    p.add_argument("file"); p.add_argument("--at-once", type=int, help="how many runs side by side: 1, or as many as there are places on the GPUs")
    p.add_argument("--gpus", help="the GPUs to use, such as 0,1,2,3, or all: each run gets its own"); p.add_argument("--gpus-each", type=int, default=1, help="how many of them each run needs")
    p.add_argument("--slurm", nargs="?", const="", metavar="OPTIONS", help='print a job for a cluster with everything that is still missing, such as --slurm="--gpus=1 --time=2:00:00" > job.sh')
    p.add_argument("--job", type=int, help="run only the run of this number, counted from 0 (what the job for a cluster does)"); p.add_argument("--send", action="store_true", help="run nothing, only show at Agent Town what is there")
    p.add_argument("--only-arm", help="run this arm alone, for a job on a cluster"); p.add_argument("--only-seed", type=int, help="run this seed alone")
    p.add_argument("--private", action="store_true", help="only you can open it at Agent Town"); p.add_argument("--no-stream", action="store_true", help="send nothing")
    p.add_argument("--try", dest="try_", action="store_true", help="first only one seed, and say how long the rest would take")
    p.add_argument("--table", action="store_true", help="run nothing, only print what is there")


def places(gpus, each=1):
    """[["0"], ["1"], ...]: the GPUs of each run that goes on at the same time."""
    if not gpus:
        return []
    if gpus == "all":
        try:
            said = subprocess.run(["nvidia-smi", "--query-gpu=index", "--format=csv,noheader"], capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            said = ""
        gpus = ",".join(said.split())
    have = [g.strip() for g in gpus.split(",") if g.strip()]
    if each < 1 or len(have) < each:
        raise Bad(f"There are {len(have)} GPUs for runs that need {each}. Name them, such as --gpus 0,1")
    return [have[i:i + each] for i in range(0, len(have) - each + 1, each)]


def settle(folder, spec, name, look=False):
    """The plan is written down before the first run and stays. The order of the arms is part of it: the others are compared with the first."""
    f = folder / "experiment.json"
    if f.exists():
        if (had := json.loads(f.read_text())) != spec:
            raise Bad(f"There is another experiment with the name {name}, or this one was changed after it began. Give it a new name")
        return had
    if not look:
        folder.mkdir(parents=True, exist_ok=True); new = folder / f"experiment.{os.getpid()}.new"; new.write_text(json.dumps(spec, indent=1, ensure_ascii=False)); new.replace(f)
    return spec


def cluster(spec, folder, a, file):
    """A Slurm job array: one job for each run that is still missing."""
    todo, all_ = missing(spec, folder), order(spec)
    if not todo:
        raise Bad("Every run is finished")
    me = [sys.executable, *(["-m", "town", "program"] if __package__ else [str(pathlib.Path(__file__).resolve())]), str(file)]; at = [all_.index(x) for x in todo]; near = []
    for i in at:                                        # 0-9,14 and not every number, since a script has a longest line
        near[-1:] = [(near[-1][0], i)] if near and near[-1][1] == i - 1 else [*near[-1:], (i, i)]
    return "\n".join(["#!/bin/bash", f"#SBATCH --job-name={spec['name']}", "#SBATCH --array=" + ",".join(f"{x}-{y}" if y > x else str(x) for x, y in near), f"#SBATCH --output={folder}/slurm-%a.txt",
                      *(f"#SBATCH {x}" for x in shlex.split(a.slurm or "")), f"cd {shlex.quote(os.getcwd())}", shlex.join(me) + ' --job "$SLURM_ARRAY_TASK_ID"',
                      "", f"# Hand it in with sbatch. Then: {shlex.join(me)} --table, or --send to show it at Agent Town."])


# ---------- from Python ----------
class Compared:
    """What compare gives back. Printed, it is the comparison; runs are the single runs, and against(arm) is what the runs say about one arm."""
    def __init__(self, spec, folder, runs):
        self.spec, self.folder, self.runs = spec, folder, runs

    def against(self, arm=None, measure=None):
        arm = arm or [a for a in self.spec["arms"] if other(self.spec, a) != a][0]
        return verdict(self.spec, self.runs, measure or measures(self.spec, self.runs)[0], arm)

    def __str__(self):
        return printed(self.spec, self.runs)

    __repr__ = __str__


def compare(f, arms=None, seeds=6, *, sweep=None, question=None, prediction=None, main=None, planned=None, against=None, name=None, at_once=1, data="data", log=print, show=False, **more):
    """Call f(seed=..., **settings) for every arm and seed, and compare what it returns: a number, or a dict of numbers. If f yields dicts such as
    {"step": 10, "loss": 0.4}, they become curves, and the last value of each counts. Finished calls are kept on disk, so calling this again only does
    what is missing. at_once runs calls in threads, which helps where the work is done outside Python, as in NumPy or PyTorch.
    show: at Agent Town too, with TOWN_SITE and TOWN_KEY set."""
    called = getattr(f, "__name__", "f"); spec = {k: v for k, v in dict(question=question or f"What changes the result of {called}?", prediction=prediction, arms=arms, sweep=sweep, seeds=seeds, main=main, planned=planned, against=against, **more).items() if v is not None}
    spec = check(spec); spec["name"] = name or re.sub(r"[^a-z0-9]+", "-", (question or called).lower()).strip("-")[:50] or "function"; spec = check(spec)
    folder = pathlib.Path(data) / "programs" / spec["name"]; spec = settle(folder, spec, spec["name"])
    try:
        code = hashlib.sha256(inspect.getsource(f).encode()).hexdigest()
    except (OSError, TypeError):
        code = None
    was = folder / "function.txt"
    if code and was.exists() and was.read_text() != code and results(spec, folder):
        raise Bad(f"{called} was changed since the runs in {folder}. Old and new runs do not mix: give this a new name")
    if code:
        was.write_text(code)

    def one(spec, folder, here, arm, seed, gpus=(), stop=None, live=None):
        d, began, said, why = place(folder, spec, arm, seed), time.monotonic(), [], None; d.mkdir(parents=True, exist_ok=True)
        try:
            x = f(seed=seed, **spec["arms"][arm])
            for v in x if inspect.isgenerator(x) else [x]:
                v = {k: float(n) if not isinstance(n, (bool, int)) else n for k, n in (v if isinstance(v, dict) else {"result": v}).items()}; said.append(json.dumps(v))
        except Exception as e:
            why = "raised " + type(e).__name__; said.append(traceback.format_exc())
        (d / "output.txt").write_text("\n".join(said) + "\n"); ns, cs, broken = gather("\n".join(said))
        r = result(dict(arm=arm, seed=seed, state="failed" if why or not (ns or broken) else "ok", numbers=ns, curves=cs, broken=broken, seconds=time.monotonic() - began, why=why or "returned no numbers"), spec); keep(d, r)
        return r
    live = None
    if show:
        site, key = os.environ.get("TOWN_SITE", "").rstrip("/"), os.environ.get("TOWN_KEY")
        if not site or not key:
            raise Bad("To show it, set TOWN_SITE, the address of the site, and TOWN_KEY, a key from your account there")
        live = Sender(folder, spec, poster(site, key), site); live.start(log or (lambda *a, **k: None))
    try:
        rs = run(spec, folder, None, at_once, log=log or (lambda *a, **k: None), done=live.done if live else lambda r: None, one=one)
    finally:
        if live:
            live.finish(not missing(spec, folder), log or (lambda *a, **k: None))
    return Compared(spec, folder, rs)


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
        folder = pathlib.Path(data or file.parent / "data").resolve() / "programs" / name
        spec = settle(folder, spec, name, a.table)
        if a.table:
            return print(printed(spec, results(spec, folder)))
        if a.slurm is not None:
            if a.gpus:
                raise Bad('Write what the cluster should give each run with an equals sign: --slurm="--gpus=1 --time=2:00:00"')
            return print(cluster(spec, folder, a, file))
        if a.job is not None:
            if not 0 <= a.job < len(order(spec)):
                raise Bad(f"There are {len(order(spec))} runs, counted from 0")
            a.only_arm, a.only_seed = order(spec)[a.job]
        only = (None, spec["seeds"][0]) if a.try_ else (a.only_arm, a.only_seed) if a.only_arm is not None or a.only_seed is not None else None
        if only and (only[0] not in (None, *spec["arms"]) or only[1] not in (None, *spec["seeds"])):
            raise Bad("There is no such arm or seed")
        live = Sender(folder, spec, poster(site, key), site, idea, "private" if a.private or access == "private" else "public") if key and site and not a.no_stream and not only else None
        if a.send:
            if not live:
                raise Bad("Nothing was sent: that needs TOWN_SITE, the address of the site, and TOWN_KEY, a key from your account there")
            live.quietly(over=not missing(spec, folder)); rs = results(spec, folder)
        else:
            if live:
                live.start()
            try:
                rs = run(spec, folder, file.parent, a.at_once, only, done=live.done if live else lambda r: None, gpus=places(a.gpus, a.gpus_each), live=live and live.live)
            finally:
                if live:
                    live.finish(not missing(spec, folder))
    except KeyboardInterrupt:
        sys.exit("\nStopped. The same command goes on from here.")
    except (Bad, OSError, ValueError) as e:
        sys.exit(str(e))
    rest = missing(spec, folder); took = [r["seconds"] for r in rs if r.get("seconds")]
    if a.try_ and rest and took:
        s = statistics.mean(took) * len(rest) / max(a.at_once or 1, len(places(a.gpus, a.gpus_each)))
        print(f"\n{len(rest)} runs are left: about " + (f"{s / 3600:.1f} hours" if s > 5400 else f"{s / 60:.0f} minutes" if s > 90 else f"{s:.0f} seconds") + ". The same command without --try goes on from here.")
    print("\n" + printed(spec, rs) + f"\n\nWhat each run printed: {folder}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run a program once for each variant and seed, and compare what comes out."); options(ap)
    main(ap.parse_args(), site=os.environ.get("TOWN_SITE", "").rstrip("/"), key=os.environ.get("TOWN_KEY"))
