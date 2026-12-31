"""An experiment with any program: a training run, a probe, an algorithm, whatever prints numbers. It runs on your own computer or cluster:

    model-experiments run FILE

The file says {question, prediction, command, variants, runs}. The command is started once for each variant and seed, in the folder of the file. {seed}, {variant} and
the names of its settings are filled in where they stand in it, and the same is in MODEL_EXPERIMENTS_SEED, MODEL_EXPERIMENTS_VARIANT and MODEL_EXPERIMENTS_SETTINGS (JSON). The program
prints a line of JSON whenever it has numbers, such as {"accuracy": 0.91}, or {"step": 100, "loss": 0.4} for a curve. The last value of each counts.
Runs with one seed are compared with each other. Everything a program prints stays here, in the folder of its run (MODEL_EXPERIMENTS_OUT); only the numbers can be shown.
What it saves in that folder, such as a trained model, stays here too: a run only lists its name and fingerprint, so that a later experiment can say it uses it ("uses").
A run that is tried again finds there what it had saved, so a long training can go on from its last checkpoint. "sweep": {"lr": [0.1, 0.01], "width": [64, 256]}
makes an arm of every combination, and "minutes" ends a run that takes longer. --gpus 0,1,2,3 gives each run a GPU of its own, and --slurm prints a job for a cluster.

From Python, without any file:   compare(train, {"small": {"width": 64}, "large": {"width": 256}})
This file needs nothing but Python, so it also works alone: python3 program.py FILE."""
import argparse, bisect, concurrent.futures, csv, difflib, functools, hashlib, http.client, inspect, itertools, json, math, os, pathlib, queue, re, shlex, signal, socket, statistics, subprocess, sys, threading, time, traceback, urllib.error, urllib.request

SITE = (os.environ.get("MODEL_EXPERIMENTS_SITE") or "https://modelexperiments.com").rstrip("/")
ARMS, SEEDS, RUNS, NUMBERS, CURVES, POINTS = 60, 200, 2000, 40, 12, 200      # at most
# Where a run goes: these three words are everywhere, as options, as the setting, in the question and on the pages of the site (model_experiments/web/forms.js).
SHARE = {"public": "On Model Experiments. Everyone can see it.", "private": "On Model Experiments. Only you, until you publish it.", "local": "Stays on this computer. Best for confidential work."}
UNTIL = "Only you can see it, until you publish it on its page there."


def until(was, now=None):
    """What to add to an address: that only its owner sees it, and that who may see something is changed on its page once it is there. was: how it was sent the first time."""
    return ("\n" + UNTIL if was == "private" else "\nIt's already public there, because it was sent before. You can change that on its page." if was == "public" and now == "private" else "")


ROWS = 60                                                # variants, where the numbers are only brought: a benchmark has many models
SPEC = {"name", "question", "prediction", "command", "arms", "sweep", "minutes", "seeds", "against", "main", "planned", "code", "models", "uses", "idea", "access", "note", "source"}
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


def named(text, most=50, otherwise="experiment"):
    """A name for a folder out of a question. Where little of it is left, because it is written in other letters than these, a short mark keeps two of them apart."""
    said = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-"); lost = sum(c.isalpha() for c in text) > 2 * sum(c.isalpha() for c in said)
    return "-".join(filter(None, [said[:most - 9 if lost else most].strip("-") or otherwise, hashlib.sha256(text.encode()).hexdigest()[:8] if lost else ""]))


NAMES = dict(variants="arms", runs="seeds", measure="main", why="note")      # the names in a file, and the older ones that are kept


def renamed(x, names):
    """A file with the names that are kept. Two names for one thing in one file could mean two things, so that is refused."""
    if both := [(new, old) for new, old in names.items() if new in x and old in x]:
        raise Bad(f"{both[0][0]} and {both[0][1]} mean the same thing. Keep {both[0][0]}")
    return {names.get(k, k): v for k, v in x.items()}


def as_written(x):
    """The file of a program with the names that are kept."""
    return renamed(x, NAMES) if isinstance(x, dict) else x


def many_seeds(v, most=SEEDS, word="seeds"):
    """The seeds as a list: 6 stands for 1 to 6. The same rule for every kind of experiment with seeds."""
    out = list(range(1, v + 1)) if type(v) is int and 1 <= v <= most else v
    if not isinstance(out, list) or not 1 <= len(out) <= most or not all(type(s) is int and 0 <= s < 2 ** 53 for s in out) or len(set(out)) < len(out):
        raise Bad(f"{word} is how many, from 1 to {most:,}" + (", or a list of different whole numbers" if word == "seeds" else "") + f", and here it is {str(v)[:60]}")
    return out


def check(spec):
    """The experiment with everything filled in, or Bad. The site checks with this too, so it says the same there."""
    if not isinstance(spec, dict) or set(spec) - SPEC:
        odd = min(set(spec) - SPEC, key=str) if isinstance(spec, dict) else ""; near = difflib.get_close_matches(str(odd), SPEC | set(NAMES), 1)
        raise Bad(f"The experiment has an unknown part: {str(odd)[:60]}" + (f". Did you mean {near[0]}?" if near else "") if odd else "The file holds one experiment, in {}")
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
    arms, most = {**(spec.get("arms") or {}), **swept(spec["sweep"])} if spec.get("sweep") and isinstance(spec.get("arms") or {}, dict) else spec.get("arms"), ARMS if c is not None else ROWS
    if not isinstance(arms, dict) or not 1 <= len(arms) <= most or not all(isinstance(x, dict) and len(json.dumps(x)) <= 4000 for x in arms.values()):
        raise Bad(f"variants names 1 to {most} variants, each with its settings: {{\"small\": {{\"width\": 128}}, \"large\": {{\"width\": 512}}}}")
    out["arms"] = {words(a, 1, 60, "The name of a variant"): x for a, x in arms.items()}
    for w in c or ():                                   # a misspelt name would reach the program as it stands, and all runs would be alike
        for m in FILL.finditer(w):
            k = m[1]
            if k in ("arm", "variant", "seed") or k != k.strip() or not re.search("[a-zA-Z_]", k) or w[:m.start()][-1:] in ("$", "{"):
                continue                                # meant for the program itself
            if lack := [a for a, x in arms.items() if k not in x]:
                raise Bad(f"The command has {m[0]}, and {'no variant has a' if len(lack) == len(arms) else f'“{lack[0]}” has no'} setting called {k}. What can be filled in: "
                          + ", ".join(dict.fromkeys(["seed", "variant", *(n for x in arms.values() for n in x)]))[:300] + f". If the braces are meant for the program itself, put spaces inside: {{ {k} }}")
    seeds = many_seeds(enough({**spec, "arms": out["arms"]}) if spec.get("seeds") is None else spec["seeds"])
    if len(seeds) * len(arms) > RUNS:
        raise Bad(f"An experiment has up to {RUNS} runs")
    out["seeds"] = seeds
    if spec.get("minutes") is not None:
        if type(spec["minutes"]) not in (int, float) or not 0 < spec["minutes"] <= 100_000:
            raise Bad("minutes is how long one run may take")
        out["minutes"] = spec["minutes"]
    if spec.get("against"):
        if not isinstance(spec["against"], dict) or not all(x in out["arms"] for pair in spec["against"].items() for x in pair):
            raise Bad("against says which variant another one is compared with, and both must be there")
        out["against"] = spec["against"]
    if spec.get("main"):
        out.update(main=words(spec["main"], 1, 60, "The number that decides it"), planned=spec.get("planned", len(seeds)))
        if type(out["planned"]) is not int or not 1 <= out["planned"] <= SEEDS:
            raise Bad("planned is the number of seeds after which it is decided")
    for k, most, what in (("code", 500, "The address of the code"), ("note", 3000, "The note")):
        if spec.get(k):
            out[k] = words(spec[k], 1, most, what)
    if out.get("code") and not re.fullmatch(ADDRESS, out["code"]):
        raise Bad("code is the whole address of the code, beginning with https://")
    if spec.get("source"):                              # published work that the numbers were copied from: whoever sends them did not run anything
        out["source"] = words(spec["source"], 1, 500, "The address of the source")
        if not re.fullmatch(ADDRESS, out["source"]) or c is not None:
            raise Bad("source is the whole address of published work, beginning with https://, and only for numbers that were copied")
    if spec.get("models"):
        if not isinstance(spec["models"], list) or len(spec["models"]) > ROWS:
            raise Bad(f"models names up to {ROWS} models")
        out["models"] = [words(m, 1, 100, "The name of a model") for m in spec["models"]]
    if spec.get("uses"):                                # what every run starts from: a model, a dataset, or another experiment
        if not isinstance(spec["uses"], list) or len(spec["uses"]) > 20:
            raise Bad("uses names up to 20 things that the runs build on")
        out["uses"] = [words(u, 1, 300, "What the runs use") for u in spec["uses"]]
        if any("://" in u and not re.fullmatch(ADDRESS, u) for u in out["uses"]):
            raise Bad("An address in uses begins with https://")
    if spec.get("name"):
        if not isinstance(spec["name"], str) or not re.fullmatch(r"[a-z0-9-]{1,60}", spec["name"]):
            raise Bad("The name can have lowercase letters, digits and hyphens")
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
    return type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e30


def result(r, spec):
    """One run as it is kept and shown: numbers and curves, and nothing that a program printed otherwise."""
    if not isinstance(r, dict) or r.get("arm") not in spec["arms"] or r.get("seed") not in spec["seeds"] or r.get("state") not in ("ok", "failed", "running"):
        raise Bad("A run names a variant and a seed of this experiment, and its state: ok, failed or running")
    ns, cs = r.get("numbers") or {}, r.get("curves") or {}
    if not isinstance(ns, dict) or len(ns) > NUMBERS or not all(isinstance(k, str) and 0 < len(k) <= 60 for k in ns):
        raise Bad(f"A run has up to {NUMBERS} numbers, each with a name of up to 60 characters")
    if odd := [k for k, v in ns.items() if not real(v)]:
        raise Bad(f"“{odd[0]}” isn't a plain number below 1e30")
    if not isinstance(cs, dict) or len(cs) > CURVES or not all((k in ns or k in (r.get("broken") or [])) and isinstance(c, list) and len(c) <= POINTS and all(isinstance(p, list) and len(p) == 2 and real(p[0]) and real(p[1]) for p in c) for k, c in cs.items()):
        raise Bad(f"A run has up to {CURVES} curves of up to {POINTS} points")
    out = dict(arm=r["arm"], seed=r["seed"], state=r["state"], numbers=ns, curves=cs)
    if r.get("broken"):                                 # numbers whose last value was none: a training run that diverged, for example
        if not isinstance(r["broken"], list) or len(r["broken"]) > NUMBERS or not all(isinstance(k, str) and 0 < len(k) <= 60 and k not in ns for k in r["broken"]):
            raise Bad("Broken numbers are listed by name and have no value")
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


def thin(c):
    return c if len(c) <= POINTS else [c[round(i * (len(c) - 1) / (POINTS - 1))] for i in range(POINTS)]


def gather(text, earlier=""):
    """(last value of each number, its curve if it came with a step, the numbers that ended as NaN or infinity) out of what a program printed.
    A number that broke keeps its curve up to there but has no value: the last good one would make a run that diverged look like a success.
    earlier: what an attempt that broke off had printed. Its curves stay up to the step where this one begins, so one that began anew shows nothing of it."""
    old, ns, cs, broken = gather_(earlier)[1] if earlier else {}, *gather_(text)
    cs = {k: {**{t: v for t, v in old.get(k, {}).items() if t < next(iter(c))}, **c} for k, c in cs.items()}
    return ns, {k: thin([[t, v] for t, v in c.items()]) for k, c in cs.items() if len(c) > 1}, list(broken)


def gather_(text):
    """({number: its last value}, {number: {step: value}}, {number that ended as none: True}), whole."""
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
    return ns, cs, broken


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
    have = {"variant": arm, **settings, "arm": arm, "seed": seed}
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
    env = {**os.environ, "MODEL_EXPERIMENTS_ARM": arm, "MODEL_EXPERIMENTS_VARIANT": arm, "MODEL_EXPERIMENTS_SEED": str(seed), "MODEL_EXPERIMENTS_SETTINGS": json.dumps(settings), "MODEL_EXPERIMENTS_OUT": str(d), "PYTHONUNBUFFERED": "1"}
    if gpus:
        env.update(dict.fromkeys(("CUDA_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES"), ",".join(gpus)))
    def so_far(state, **more):
        ns, cs, broken = gather(file.read_text(errors="replace"), old.read_text(errors="replace") if old.exists() else "")
        return result(dict(arm=arm, seed=seed, state=state(ns, broken) if callable(state) else state, numbers=ns, curves={k: c for k, c in cs.items() if k in ns or k in broken}, broken=broken, seconds=time.monotonic() - began, **more, **made), spec)
    why, told = None, began
    with open(file, "wb") as out:
        try:
            p = subprocess.Popen(command, cwd=here, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            out.write(f"It couldn't be started: {e}\n".encode()); code, why = 127, "it couldn't be started"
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


def said_last(file):
    """The last line that a program printed, which mostly says why it ended."""
    lines = file.read_text(errors="replace").split("\n") if file.exists() else []
    return next((x.strip()[:300] for x in reversed(lines) if x.strip()), None)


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


class Under:
    """What runs of an experiment are under way, each with a small file, on this computer or on others that share the folder. --stop leaves a word for them."""
    def __init__(self, folder):
        self.stop, self.mine = folder / "stop", folder / "under-way" / f"{socket.gethostname()}-{os.getpid()}"

    @classmethod
    def there(cls, folder):
        out = []
        for f in (folder / "under-way").glob("*"):
            host, _, pid = f.name.rpartition("-")
            if host == socket.gethostname():
                try:
                    os.kill(int(pid), 0)
                except ProcessLookupError:              # it ended without a word
                    f.unlink(missing_ok=True); continue
                except (OSError, ValueError):
                    pass
            out.append(f)
        return out

    def __enter__(self):
        if not self.there(self.stop.parent):
            self.stop.unlink(missing_ok=True)
        self.mine.parent.mkdir(parents=True, exist_ok=True); self.mine.touch(); self.event = threading.Event(); return self

    def __exit__(self, *a):
        self.mine.unlink(missing_ok=True)

    def set(self):
        self.event.set()

    def is_set(self):
        return self.event.is_set() or self.stop.exists()


def halted(folder):
    """Stop what is under way, from another window. A run that is cut off begins again the next time, or goes on from what it saved."""
    if not Under.there(folder):
        return "None of it was running"
    (folder / "stop").touch(); return "It's stopping now, and finished runs are kept. Start it again to continue"


def run(spec, folder, here, at_once=None, only=None, log=print, done=lambda r: None, gpus=(), live=None, one=run_one):
    """All runs that have no result yet. One that failed is tried again when this is called again. gpus: names of GPUs for each place, such as [["0"], ["1"]]:
    a run has its GPUs for itself, and there are as many places as that."""
    with Under(folder) as stop:
        return run_(spec, folder, here, at_once, only, log, done, gpus, live, one, stop)


def among(only, arm, seed):
    """only: (a variant or None, seeds or None) when just a part is to run."""
    return not only or only[0] in (None, arm) and (only[1] is None or seed in only[1])


def run_(spec, folder, here, at_once, only, log, done, gpus, live, one, stop):
    todo = [x for x in missing(spec, folder) if among(only, *x)]
    n = min(at_once or len(gpus) or 1, len(gpus) or 10 ** 6); lock, free = threading.Lock(), queue.SimpleQueue()
    for g in gpus or [()] * n:
        free.put(g)
    had, tried = any(r["state"] == "ok" for r in results(spec, folder)), []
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
            tried.append(r["state"] == "ok")
            if tried[-1] is False and tried.count(False) == 1 and (last := said_last(place(folder, spec, *x) / "output.txt")):
                log(f"    Its last line: {last}")
            if not had and not any(tried) and len(tried) == len(spec["arms"]) < len(todo) and not stop.is_set():
                stop.set(); log("Stopped: the first run of every variant failed. Fix the program or the file, then start it again.")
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
    if stop.stop.exists():
        log("It was stopped. The same command continues from here.", flush=True)
    return results(spec, folder)


# ---------- what the runs say ----------
LOOKED = 50                                             # of all measures of a run of agents about so many apply to one experiment (43 to 59 in ours). It stays the same when the engine gets a new one
SPARE_RUNS = 2                                         # more than the fewest that can decide, or a single run that goes the other way would leave everything open
CLEAR, JOINED = .05, 11                                # the usual line, and how many arms can join an experiment later


def other(spec, arm):
    """The arm that this one is compared with."""
    return (spec.get("against") or {}).get(arm, next(iter(spec["arms"])))


def compared(spec):
    """The arms that are compared with another one."""
    return [a for a in spec["arms"] if other(spec, a) != a]


def sides(rs, measure):
    out = {}
    for r in rs:
        if r["state"] == "ok" and measure in r["numbers"]:
            out.setdefault(r["arm"], {})[r["seed"]] = r["numbers"][measure]
    return out


@functools.lru_cache(1000)                              # without ties the ranks are the same for every measure
def ways(ranks):
    """In how many of all ways to choose some of these ranks they add up to each total: a field of n + 2 bits for each, side by side in one very long
    number, so adding a rank is one shift and one sum, and 200 pairs take a moment."""
    size, out = len(ranks) + 2, 1
    for r in ranks:
        out += out << r * size
    return out


@functools.lru_cache(1000)
def deals(ranks, k):
    """The same for all ways to choose exactly k of them."""
    size, out = len(ranks) + 2, [1] + [0] * k
    for i, r in enumerate(ranks):
        for c in range(min(i + 1, k), 0, -1):
            out[c] += out[c - 1] << r * size
    return out[k]


def upto(ranks, total, k=None):
    """The share of all ways in which the chosen ranks, k of them or any number, add up to this total or less."""
    size = len(ranks) + 2
    return ((ways(ranks) if k is None else deals(ranks, k)) & (1 << (total + 1) * size) - 1) % ((1 << size) - 1) / (2 ** len(ranks) if k is None else math.comb(len(ranks), k))      # the rest of this division is the sum of all fields


@functools.lru_cache(1000)
def outside(n, k=None):
    """How many of the ordered averages of n pairs chance rules out at each end, at p .05. With k: of the ordered differences between n runs and k others."""
    ranks, least = tuple(range(1, n + (k or 0) + 1)), k * (k + 1) // 2 if k else 0
    return bisect.bisect_right(range(n * k if k else n * (n + 1) // 2), CLEAR, key=lambda total: 2 * upto(ranks, least + total, k))


def chance(a, b):
    """(p, pairs) for two arms, each {seed: value}: Wilcoxon's signed-rank test, counted exactly. Runs with the same seed form a pair. If the change did nothing,
    each difference could as well have had the other sign, so p is the share of all 2^n ways to set the signs that are at least as one-sided. It assumes no shape
    of the numbers, and no difference is too small to count, except what is only the rounding of a computer."""
    both = [s for s in a if a[s] is not None and b.get(s) is not None]; least = 1e-12 * max((abs(x[s]) for x in (a, b) for s in both), default=0) or 1
    d = [x for x in (round((b[s] - a[s]) / least) for s in both) if x]; size = sorted(map(abs, d))
    ranks = [bisect.bisect_left(size, abs(x)) + bisect.bisect_right(size, abs(x)) + 1 for x in d]      # twice the rank, so that ties stay whole numbers
    up = sum(r for r, x in zip(ranks, d) if x > 0); few = min(up, sum(ranks) - up)
    return (min(1, 2 * upto(tuple(sorted(ranks)), few)) if both else None), len(both)


def effect(a, b):
    """(usual difference, low, high) of the pairs: the middle of the averages of every two differences (Hodges and Lehmann), and all that chance does not rule out
    at p .05, so the range and p agree, unless some pairs do not differ: those say nothing about
    whether there is an effect (p leaves them out), but they do say that it is small (the range counts them), so it can then reach zero although p is low. It holds the true one in about 95 of 100 such experiments. Below 6 pairs there is no such range."""
    d = [b[s] - a[s] for s in a if a[s] is not None and b.get(s) is not None]
    if not d:
        return None, None, None
    mid, k = sorted((x + y) / 2 for i, x in enumerate(d) for y in d[i:]), outside(len(d))
    return statistics.median(mid), *((mid[k - 1], mid[-k]) if k else (None, None))


def dealt(a, b):
    """(p, runs on the smaller side, usual difference, low, high) for futures of one moment. They share a past and nothing after it, so no two of them form a pair.
    If the change did nothing, the runs could as well have been dealt to the two sides in any other way: Wilcoxon's rank-sum test, counted exactly over all of them,
    and the range that goes with it (Hodges and Lehmann)."""
    x, y = ([v for v in s.values() if v is not None] for s in (a, b)); n, k = len(x), len(y)
    if not x or not y:
        return None, 0, None, None, None
    least = 1e-12 * max(map(abs, x + y)) or 1; whole = [round(v / least) for v in x + y]; size = sorted(whole)
    ranks = [bisect.bisect_left(size, v) + bisect.bisect_right(size, v) + 1 for v in whole]; up, all_ = sum(ranks[n:]), tuple(sorted(ranks))
    p, d, out = min(1, 2 * min(upto(all_, up, k), upto(all_, sum(ranks) - up, n))), sorted(w - v for v in x for w in y), outside(n, k)
    return p, min(n, k), statistics.median(d), *((d[out - 1], d[-out]) if out else (None, None))


def moment(spec):
    """Whether its runs are futures of one moment in one run (whatif.py)."""
    return isinstance(spec["arms"], dict) and any("branch" in (x or {}) for x in spec["arms"].values())      # a page of a program has only their names


def needed(spec, arm, named, looked):
    """(the p at which a difference counts as clear, the fewest runs of each variant with which it could be reached)"""
    first = spec.get("compared") or compared(spec); line = CLEAR / (len(first) if arm in first else JOINED) / (1 if named else looked)
    return line, next(n for n in range(1, 60) if 2 / math.comb(2 * n, n) <= line) if moment(spec) else math.ceil(1 - math.log2(line))


def enough(spec, looked=5):
    """How many runs of each variant an experiment gets when nobody says: as many as can decide it, and two more. The only place for this number, for a file, the forms and an AI.
    spec: arms, and main where a measure is named. looked: among how many measures it is looked for otherwise."""
    return SPARE_RUNS + max((needed(spec, a, bool(spec.get("main")), looked)[1] for a in compared(spec)), default=needed(dict(arms=["a", "b"]), "b", bool(spec.get("main")), looked)[1])


def hopeless(spec, looked, such="final loss"):
    """Why nothing can come out clear, whatever the runs do, with the way out, or None. Said before the first run."""
    if not compared(spec):
        return None
    n, named = len(spec["seeds"]), bool(spec.get("main")); least = max(needed(spec, a, named, looked)[1] for a in compared(spec)); most = max(least, spec.get("planned") or 0); good = max(enough(spec, looked), most)
    if n >= most:
        return None
    if named:
        return f"With {n} run{'s' * (n != 1)} of each variant nothing can come out clear" + (f', because "planned" is {most}' if most > least else "") + f'. "runs": {good} is enough.'
    return f'No measure is named, so with {n} run{"s" * (n != 1)} of each variant nothing can come out clear. Name the one that decides, such as "measure": "{such}"' + (f', with "runs": {k}' if (k := enough({**spec, "main": such})) > n else "") + f', or use "runs": {good}.'


def reason(x, looked=1):
    """Why a p below .05 is not called clear."""
    return f"one of {looked} measures" if not x["named"] and looked > 1 else "one of several comparisons" if x["line"] < CLEAR else "it didn't hold on the first runs alone"


def sentence(m, xs, middle, looked=1, show=None):
    """What came out for one measure, in the one sentence that every result begins with. xs: what weigh said of each variant that is compared. middle: {variant: its median}."""
    show = show or short; xs = [x for x in xs if x["pairs"]]; val = lambda a: f"{a} {show(middle[a])}"
    if not xs:
        have = [a for a, v in middle.items() if v is not None]
        return f"{m}: " + ", ".join(map(val, have)) + (". There's nothing to compare it with yet." if len(middle) > 1 else ".") if have else f"No run says anything about {m} yet."
    of = lambda x: f"{x['pairs']} {'runs of each' if x['split'] else 'pair' + 's' * (x['pairs'] != 1)}, p = {x['p']:.2g}"
    clear = [x for x in xs if x["held"] == "clear"]; rest = [x for x in xs if x["held"] != "clear"]
    if clear:
        said = f"Clear difference in {m}: " + "; ".join(f"{val(x['arm'])} against {val(x['against'])} ({of(x)})" for x in clear[:4]) + (f"; and {len(clear) - 4} more" if len(clear) > 4 else "") + "."
        return said + (f" Not clear for {', '.join(x['arm'] for x in rest[:6])}{' and others' if len(rest) > 6 else ''}." if rest else "")
    who = list(dict.fromkeys(a for x in xs for a in (x["against"], x["arm"]))); best = min(xs, key=lambda x: x["p"])
    return ("Too few runs to say anything about " if all(x["held"] == "few" for x in xs) else "No clear difference in ") + f"{m}: " + ", ".join(map(val, who[:6])) + (f" and {len(who) - 6} more" if len(who) > 6 else "") + f" ({of(best)}" + (f", {reason(best, looked)}" if best["held"] == "maybe" else "") + ")."


def alone(spec, arm):
    """The same experiment with only this variant and the one it is compared with. A difference stays judged as one of all that are compared."""
    base = other(spec, arm); return {**spec, "arms": {a: spec["arms"][a] for a in dict.fromkeys([base, arm])}, "against": {arm: base} if arm != base else {}, "compared": spec.get("compared") or compared(spec)}


def grown(had, spec, begun):
    """The seeds of an experiment that is started again: those of its file, and all that runs here have begun with. Runs that were added stay part of it. begun(seed)."""
    keep = [s for s in had if s in spec or begun(s)]; return keep + [s for s in spec if s not in keep]


def weigh(spec, arm, a, b, named, looked):
    """What the runs say about one measure of one arm: the only place that says "clear". a, b: {seed: value} of the arm it is compared with and of its own, in the order that counts.
    .05 is shared out among all comparisons that were made: the arms, and also the measures looked at (`looked`), unless this one was named beforehand.
    An arm that joined later has a share of its own, so it takes nothing from the others. A named measure is decided on the first so many pairs, never
    fewer than can decide it, so nobody can stop when it looks good; what came later must agree. The other measures wait for the same number of pairs. Where no
    number was planned, they are judged only each time the pairs have doubled: looking after every pair called chance clear in 1 of 4 experiments.
    Futures of one moment (`split`) are no pairs: there `pairs` counts the futures on each side, and higher and lower every future of the one side set against every one of the other."""
    split = moment(spec); line, least = needed(spec, arm, named, looked)
    planned = max(spec.get("planned") or 0, least); d = {s: b[s] - a[s] for s in a if a[s] is not None and b.get(s) is not None}
    (p, n, by, low, high) = dealt(a, b) if split else (*chance(a, b), *effect(a, b))
    many = planned if spec.get("planned") or n < planned else planned << int(math.log2(n / planned))
    if split:
        early = lambda x: dict([(s, v) for s, v in x.items() if v is not None][:many]); q = dealt(early(a), early(b))[0]; gaps = [w - v for v in a.values() for w in b.values() if v is not None and w is not None]
    else:
        q = chance({s: a[s] for s in list(d)[:many]}, b)[0]; gaps = d.values()
    held = "none" if not n else "few" if n < (planned if named else 4 if split else 6) else "clear" if n >= planned and max(p, q) <= line else "maybe" if p < CLEAR else "unclear"
    return dict(arm=arm, against=other(spec, arm), split=split, pairs=n, higher=sum(x > 0 for x in gaps), lower=sum(x < 0 for x in gaps), p=p, held=held, line=line, named=named, planned=planned if named else None, by=by, low=low, high=high)


def measures(spec, rs):
    """Every number, the one that decides it first."""
    names = list(dict.fromkeys(k for r in rs if r["state"] == "ok" for k in [*r["numbers"], *r.get("broken", ())]))
    return sorted(names, key=lambda m: m != spec.get("main"))


def verdict(spec, rs, measure, arm):
    """What the runs say about one number of one arm. One that was not named beforehand was picked out of all numbers there are."""
    base = other(spec, arm); by = sides(rs, measure); a, b = by.get(base, {}), by.get(arm, {})
    v = weigh(spec, arm, {s: a[s] for s in spec["seeds"] if s in a}, b, spec.get("main") == measure, max(1, len(measures(spec, rs))))
    lost = {x: sum(r["arm"] == x and measure in r.get("broken", ()) for r in rs) for x in (base, arm)}
    if sum(lost.values()) and v["held"] == "clear":     # the runs that broke are missing from the pairs, so what is left may be the lucky ones
        v["held"] = "maybe"
    return dict(broken=lost, measure=measure, **v)


def short(v):
    return "-" if v is None else f"{v:,}" if isinstance(v, int) else f"{v:.4g}"


def verdicts(spec, rs, m):
    """(the sentence about one number, whether any of it is clear)"""
    by = sides(rs, m); xs = [verdict(spec, rs, m, a) for a in compared(spec)]
    return sentence(m, xs, {a: statistics.median(by[a].values()) if by.get(a) else None for a in spec["arms"]}, max(1, len(measures(spec, rs)))), any(x["held"] == "clear" for x in xs)


SHOWN = 5                                               # numbers in the table besides the one that decides, unless all are asked for


def middle(v, short=short):
    """The runs of one variant as three columns: the median, the lowest to the highest, and how many."""
    return (short(statistics.median(v)), f"{short(min(v))} to {short(max(v))}", f"{len(v)} run" + ("s" if len(v) != 1 else " ")) if v else ("-", "", "")


def odds(x, first, looked):
    """The last column: p, and whether that is clear."""
    return f"p={x['p']:.2g}" + {"clear": ", clear", "few": ", too few runs", "maybe": f", not clear: {reason(x, looked)}"}.get(x["held"], "") + (f", against {x['against']}" if x["against"] != first else "") if x["pairs"] else ""


def laid(groups):
    """Measures one below another, for agents and programs alike, with all columns in line: [(its name, [(variant, *middle(), odds())])]."""
    wide = [max((len(l[i]) for _, lines in groups for l in lines), default=0) for i in range(4)]; wide[0] = min(wide[0], 34); out = []
    for m, lines in groups:
        out += ["", m]
        for l in lines:
            out += [f"  {l[0]}"] * (len(l[0]) > wide[0]) + ["  " + "  ".join([("" if len(l[0]) > wide[0] else l[0]).ljust(wide[0]), l[1].rjust(wide[1]), l[2].ljust(wide[2]), l[3].rjust(wide[3]), l[4]]).rstrip()]
    return out


def read_as(arms):
    return ["Each line: the median run, the lowest to the highest, and how many runs.", *([f"p: how often chance alone makes a difference this large to “{next(iter(arms))}”."] if len(arms) > 1 else [])]


def span(s):
    return f"about {s / 3600:.1f} hours" if s > 5400 else f"about {s / 60:.0f} minutes" if s > 90 else f"about {max(2, s):.0f} seconds"


def anew(name):
    """What to type for a changed file, where the commands of the engine are there."""
    if not __package__:
        return ""
    from . import ME
    return f": {ME} run FILE --name {named(name, 40)}-2"


def printed(spec, rs, every=False):
    """What came out: the sentence that answers the question, the number that decides it, and the others. every: all of them."""
    mine = [r for r in rs if r["arm"] in spec["arms"]]; ok = [r for r in mine if r["state"] == "ok"]; all_, main = measures(spec, rs), spec.get("main"); shown = all_ if every else all_[:1] if main in all_ else all_[:SHOWN]; looked = max(1, len(all_)); out = []
    if ok and main and main not in all_:
        first = f"No run printed “{main}”, which was meant to decide it. They printed: {', '.join(all_) or 'nothing else'}."
    elif not ok:
        first = "No run is finished yet, so there is nothing to compare."
    elif main or len(all_) == 1:
        first = verdicts(spec, rs, all_[0])[0]
    else:
        clear = [m for m in all_ if verdicts(spec, rs, m)[1]]; first = "No deciding measure was named. " + (f"Clear among all {len(all_)}: {', '.join(clear[:5])}." if clear else f"None of the {len(all_)} differs clearly.")
    for m in shown:
        lines = []
        for a in spec["arms"]:
            v = list(sides(rs, m).get(a, {}).values()); x = verdict(spec, rs, m, a) if a != other(spec, a) else None; lost = sum(r["arm"] == a and m in r.get("broken", ()) for r in rs)
            lines.append((a, *middle(v), ", ".join(filter(None, [odds(x, next(iter(spec["arms"])), looked) if x else "", f"{lost} ended as no number" if lost else "" if v else "no run yet"]))))
        out.append((m + (", which decides it" if m == main else ""), lines))
    more = len(all_) - len(shown)
    return "\n".join([first, "", spec["question"], f"Predicted: {spec.get('prediction') or 'nothing was written down'}", *laid(out), "", *([f"{more} more measure{'s' * (more != 1)}: --all"] if more else []), *(read_as(spec["arms"]) if out else []), "", f"{len(ok)} of {len(spec['arms']) * len(spec['seeds'])} runs are finished" + (f", {len(mine) - len(ok)} failed" if len(mine) > len(ok) else "") + "."])


def table_to(file, rows):
    """Rows as a table for one's own sums, the same for every kind of experiment: .csv or .jsonl. Rows may have different columns."""
    file = pathlib.Path(file); rows = iter(rows)
    with open(file, "w", newline="", encoding="utf-8") as f:
        if file.suffix != ".csv":
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows); return
        rows = list(rows); w = csv.DictWriter(f, list(dict.fromkeys(k for x in rows for k in x))); w.writeheader()
        w.writerows({k: "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v for k, v in x.items()} for x in rows)      # nothing that a spreadsheet would run


def save(spec, rs, file):
    table_to(file, (dict(variant=r["arm"], seed=r["seed"], state=r["state"], seconds=r.get("seconds"), **{k if k not in ("variant", "seed", "state", "seconds") else k + "_": v for k, v in r["numbers"].items()}) for r in rs))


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
            self.keep(dict(site=self.site, name=self.post("programs", program=self.spec, **self.more)["name"], access=self.more["access"], seeds=self.spec["seeds"], sent={}))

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
        there = self.at.get("seeds") or self.spec["seeds"]
        if going := [r for r in list(self.now.values()) if r["seed"] in there]:
            self.post("programs/" + self.at["name"], runs=going[:20])
        new = [r for r in results(self.spec, self.folder) if r["seed"] in there and self.at["sent"].get(f"{r['arm']}/{r['seed']}") != r["state"]]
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
                more = len({*self.spec["seeds"]} - {*(self.at.get("seeds") or self.spec["seeds"])})
                log(f"To see at {self.link}" + until(self.at.get("access"), self.more["access"]) + (f"\nRuns added later stay here ({more} of each variant), because the number there is fixed when it's first sent." if more else ""), flush=True)
        except Exception as e:
            if not self.told or over:
                self.told = True; log(f"Not shown at Model Experiments: {e}. The runs continue, and the same command sends them later.", flush=True)


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):                     # a key goes to the site it is for and nowhere else
        return None


KNOWN = set()                                           # addresses where Model Experiments has answered


class Elsewhere(ConnectionError):
    """Model Experiments does not answer at this address, so nothing goes there."""


def known(site, timeout=10):
    """Asked once, without a key and before anything else is sent: is this Model Experiments? An address can show the page of somebody else. model_experiments/hub.py has the same, since each of the two files also works alone."""
    if site in KNOWN:
        return
    try:
        try:
            r = urllib.request.build_opener(Stay).open(site + "/api/well", timeout=timeout)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            said = r.read(1000) if r.status in (200, 503) else b""      # 503: it is not well, and says who it is all the same
    except (OSError, http.client.HTTPException):
        said = b""
    try:
        ours = json.loads(said).get("site") == "Model Experiments"
    except (ValueError, AttributeError, RecursionError):
        ours = False
    if not ours:
        raise Elsewhere(f"{site.partition('://')[2]} does not answer as Model Experiments, so nothing was sent")
    KNOWN.add(site)


def poster(site, key=None):
    """post(path, **body) for this file on its own, without the rest of the engine."""
    if not site.startswith(("https://", "http://127.0.0.1:", "http://localhost:")):
        raise Bad("a key is only sent over https" if key else "numbers are sent only to an address with https, or to 127.0.0.1 and localhost")
    def post(path, **body):
        known(site)
        r = urllib.request.Request(f"{site}/api/{path}", json.dumps({k: v for k, v in body.items() if v is not None}).encode(), {"Content-Type": "application/json", **({"Authorization": "Bearer " + key} if key else {})}, method="POST")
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


GUEST = "Without an account, as “Guest (no account)”. Only the numbers go, everyone can see them, and you get a private link to delete them or take them into an account."


def as_guest(site, spec, rs, log=print):
    """Show an experiment's numbers without an account. The private link that comes back is the only way to change anything about them, so it is what this returns."""
    post = poster(site); at = post("guest", kind="numbers", program=spec); link = site + at["claim"]; secret = at["claim"].partition("#")[2]
    log(f"To see at {site}{at['href']}\nYour private link, to delete it or to take it into an account:\n{link}", flush=True)      # before the rest, so that it is not lost when the rest fails
    for i in range(0, len(rs), 10):
        post("guest", kind="numbers", token=secret, runs=rs[i:i + 10], over=i + 10 >= len(rs))
    return link


fold = str                                              # how long lines are shown; the command line cuts them for its window (local.py)


def fault(e):
    """What was wrong with what somebody typed, in one sentence."""
    if isinstance(e, OSError) and e.filename:
        return f"The file {e.filename} can't be read: {e.strerror}"
    return f"The file isn't valid JSON: {e.msg} in line {e.lineno}, column {e.colno}" if isinstance(e, json.JSONDecodeError) else str(e)[:1].upper() + str(e)[1:]


def choice(p, words=tuple(SHARE)):
    """The options that say where it goes, the same for every command. Without one it goes where the person chose once."""
    g = p.add_mutually_exclusive_group()
    for w in words:
        g.add_argument("--" + w, dest="share", action="store_const", const=w, help=SHARE[w])
    return g


def options(p):
    p.add_argument("file"); p.add_argument("--at-once", type=int, help="how many runs side by side: 1, or as many as there are places on the GPUs")
    p.add_argument("--gpus", help="the GPUs to use, such as 0,1,2,3, or all: each run gets its own"); p.add_argument("--gpus-each", type=int, default=1, help="how many of them each run needs")
    p.add_argument("--slurm", nargs="?", const="", metavar="OPTIONS", help='print a job for a cluster with everything still missing, such as --slurm="--gpus=1 --time=2:00:00" > job.sh')
    p.add_argument("--job", type=int, help="run only the run of this number, counted from 0 (what the job for a cluster does)"); p.add_argument("--publish", action="store_true", help="run nothing, only show what's there at Model Experiments")
    p.add_argument("--only-variant", "--only-arm", dest="only_arm", help="run only this variant, for a job on a cluster"); p.add_argument("--only-seed", type=int, help="run only this seed")
    choice(p)
    p.add_argument("--try", dest="try_", action="store_true", help="run only one seed first, and say how long the rest would take")
    p.add_argument("--table", action="store_true", help="run nothing, only print what's there"); p.add_argument("--all", action="store_true", help="every measure"); p.add_argument("--save", metavar="FILE", help="every run as a table, .csv or .jsonl")
    p.add_argument("--stop", action="store_true", help="stop it, from another window")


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
        if (had := json.loads(f.read_text())) != spec and not look and not (folder / "sent.json").exists() and not any(r["state"] == "ok" for x in (had, spec) for r in results(x, folder)):
            had = spec; new = folder / f"experiment.{os.getpid()}.new"; new.write_text(json.dumps(spec, indent=1, ensure_ascii=False)); new.replace(f)       # no run has given a number yet, so the plan may still be corrected
        rest = lambda x: {k: v for k, v in x.items() if k not in ("seeds", "planned")}
        if had != spec and rest(had) == rest(spec) and {r["seed"] for r in results(had, folder) if r["state"] == "ok"} <= {*spec["seeds"]}:
            if not look and (sent := folder / "sent.json").exists() and "seeds" not in (at := json.loads(sent.read_text())):
                sent.write_text(json.dumps({**at, "seeds": had["seeds"]}))      # what the site was told, and it takes no others
            had = {**spec, **({"planned": had["planned"]} if "planned" in had else {})}      # only another number of runs, and what decides stays as it was planned
            if not look:
                f.write_text(json.dumps(had, indent=1, ensure_ascii=False))
        elif had != spec:
            raise Bad(f"“{name}” has already started, but its file has changed since: {changes(had, spec)}. Undo that, or start this one under a new name{anew(name)}")
        return had
    if not look:
        folder.mkdir(parents=True, exist_ok=True); new = folder / f"experiment.{os.getpid()}.new"; new.write_text(json.dumps(spec, indent=1, ensure_ascii=False)); new.replace(f)
    return spec


def changes(had, new, names=NAMES):
    """What is different in the file of an experiment since it began, in words."""
    def flat(x, at=""):
        return {k2: v2 for k, v in x.items() for k2, v2 in (flat(v, f"{at}{names.get(k, k)}.") if isinstance(v, dict) and v else {at + names.get(k, k): v}).items()}
    names = {old: now for now, old in names.items()}; a, b = flat(had), flat(new); say = lambda v: "nothing" if v is None else s if len(s := json.dumps(v, ensure_ascii=False)) <= 60 else s[:57] + "..."; xs = [f"{k} was {say(a.get(k))} and is {say(b.get(k))}" for k in dict.fromkeys([*a, *b]) if a.get(k) != b.get(k)]
    return "; ".join(xs[:4]) + (f"; and {len(xs) - 4} more" if len(xs) > 4 else "") or "its variants are in a different order"


def as_begun(x, programs):
    """A file that does not say how many runs goes on with as many as it began with, and one that names fewer keeps those that were added since. programs: the folder of all of them."""
    f = pathlib.Path(programs) / str(x.get("name") or named(str(x.get("question")), otherwise="program")) / "experiment.json"
    if not f.exists():
        return x
    had = json.loads(f.read_text()); over = {r["seed"] for r in results(had, f.parent) if r["state"] == "ok"}
    return {**x, "seeds": had["seeds"] if x.get("seeds") is None else grown(had["seeds"], many_seeds(x["seeds"]), over.__contains__)}


def cluster(spec, folder, a, file):
    """A Slurm job array: one job for each run that is still missing."""
    todo, all_ = missing(spec, folder), order(spec)
    if not todo:
        raise Bad("Every run is finished")
    if __package__:
        from . import ME
        then = f"{ME} show {spec['name']}, or publish {spec['name']} to show it at Model Experiments"
    me = [sys.executable, *(["-m", "model_experiments", "run", f"programs/{spec['name']}"] if __package__ else [str(pathlib.Path(__file__).resolve()), str(file)])]; at = [all_.index(x) for x in todo]; near = []
    for i in at:                                        # 0-9,14 and not every number, since a script has a longest line
        near[-1:] = [(near[-1][0], i)] if near and near[-1][1] == i - 1 else [*near[-1:], (i, i)]
    return "\n".join(["#!/bin/bash", f"#SBATCH --job-name={spec['name']}", "#SBATCH --array=" + ",".join(f"{x}-{y}" if y > x else str(x) for x, y in near), f"#SBATCH --output={folder}/slurm-%a.txt",
                      *(f"#SBATCH {x}" for x in shlex.split(a.slurm or "")), f"cd {shlex.quote(os.getcwd())}", shlex.join(me) + ' --job "$SLURM_ARRAY_TASK_ID"',
                      "", f"# Hand it in with sbatch. Then: {then if __package__ else shlex.join(me) + ' --table, or --publish to show it at Model Experiments'}."])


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


def compare(f, arms=None, seeds=None, *, sweep=None, question=None, prediction=None, main=None, planned=None, against=None, name=None, at_once=1, data="data", log=print, share="local", **more):
    """Call f(seed=..., **settings) for every arm and seed, and compare what it returns: a number, or a dict of numbers. If f yields dicts such as
    {"step": 10, "loss": 0.4}, they become curves, and the last value of each counts. Finished calls are kept on disk, so calling this again only does
    what is missing. at_once runs calls in threads, which helps where the work is done outside Python, as in NumPy or PyTorch.
    share: "public" or "private" shows it at Model Experiments too, with MODEL_EXPERIMENTS_KEY set."""
    if share not in SHARE:
        raise Bad("share is public, private or local")
    called = getattr(f, "__name__", "f"); spec = {k: v for k, v in dict(question=question or f"What changes the result of {called}?", prediction=prediction, arms=arms, sweep=sweep, seeds=seeds, main=main, planned=planned, against=against, **more).items() if v is not None}
    spec["name"] = name or named(question or called, otherwise="function"); spec = check(as_begun(spec, pathlib.Path(data) / "programs"))
    folder = pathlib.Path(data) / "programs" / spec["name"]; spec = settle(folder, spec, spec["name"])
    try:
        code = hashlib.sha256(inspect.getsource(f).encode()).hexdigest()
    except (OSError, TypeError):
        code = None
    was = folder / "function.txt"
    if code and was.exists() and was.read_text() != code and results(spec, folder):
        raise Bad(f"{called} has changed since the runs in {folder}. Old and new runs can't be mixed, so give this a new name")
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
    if share != "local":
        if not (key := os.environ.get("MODEL_EXPERIMENTS_KEY")):
            raise Bad(f"To show it, set MODEL_EXPERIMENTS_KEY, a key from {SITE}/account/settings that may start experiments")
        live = Sender(folder, spec, poster(SITE, key), SITE, access=share); live.start(log or (lambda *a, **k: None))
    try:
        rs = run(spec, folder, None, at_once, log=log or (lambda *a, **k: None), done=live.done if live else lambda r: None, one=one)
    finally:
        if live:
            live.finish(not missing(spec, folder), log or (lambda *a, **k: None))
    return Compared(spec, folder, rs)


def main(a, data=None, site=None, key=None, raw=None, here=None):
    """raw, here: what the file says and its folder, where somebody has read it already (local.py)."""
    file = pathlib.Path(a.file).resolve() if raw is None else None; here = pathlib.Path(here).resolve() if here else file.parent
    try:
        raw = json.loads(file.read_text()) if raw is None else dict(raw)
        if not isinstance(raw, dict):
            raise Bad("The file holds one JSON object")
        raw = as_written(raw); idea, access = raw.pop("idea", None), raw.pop("access", None); spec = check(as_begun(raw, pathlib.Path(data or here / "data") / "programs"))
        if "command" not in spec:
            raise Bad('The file needs a command, such as ["python3", "train.py", "--seed", "{seed}"]')
        name = spec.setdefault("name", named(spec["question"], otherwise="program"))
        folder = pathlib.Path(data or here / "data").resolve() / "programs" / name
        if (a.table or a.stop) and not (folder / "experiment.json").exists():
            raise Bad("This experiment hasn't been started on this computer")
        if a.stop:
            return print(halted(folder))
        spec = settle(folder, spec, name, a.table)
        if a.table:
            if a.save:
                save(spec, results(spec, folder), a.save)
            return print(printed(spec, results(spec, folder), getattr(a, "all", False)))
        if here.is_dir() and not a.publish:
            (folder / "from.json").write_text(json.dumps({"folder": str(here)}))      # so that it can go on by its name
        if a.slurm is not None:
            if a.gpus:
                raise Bad('Write what the cluster should give each run with an equals sign: --slurm="--gpus=1 --time=2:00:00"')
            return print(cluster(spec, folder, a, file))
        if a.job is not None:
            if not 0 <= a.job < len(order(spec)):
                raise Bad(f"There are {len(order(spec))} runs, counted from 0")
            a.only_arm, a.only_seed = order(spec)[a.job]
        only = (None, spec["seeds"][:int(a.try_)]) if a.try_ else (a.only_arm, None if a.only_seed is None else [a.only_seed]) if a.only_arm is not None or a.only_seed is not None else None
        if only and (only[0] not in (None, *spec["arms"]) or not {*(only[1] or ())} <= {*spec["seeds"]}):
            raise Bad("There is no such variant or seed")
        if a.publish and a.share == "local":
            raise Bad("--publish sends it and --local keeps it here. Choose one")
        live = Sender(folder, spec, poster(site, key), site, idea, "private" if "private" in (a.share, access) else "public") if key and site and a.share != "local" and not only else None
        if a.publish:
            if not live:
                raise Bad(f"Nothing was sent: that needs MODEL_EXPERIMENTS_KEY, a key from {site or SITE}/account/settings that may start experiments")
            live.quietly(over=not missing(spec, folder)); rs = results(spec, folder)
        else:
            if live:
                live.start()
            try:
                rs = run(spec, folder, here, a.at_once, only, done=live.done if live else lambda r: None, gpus=places(a.gpus, a.gpus_each), live=live and live.live)
            finally:
                if live:
                    live.finish(not missing(spec, folder))
    except KeyboardInterrupt:
        sys.exit("\nStopped. The same command continues from here.")
    except (Bad, OSError, ValueError) as e:
        sys.exit(fault(e))
    rest = missing(spec, folder); took = [r["seconds"] for r in rs if r.get("seconds") is not None]
    if a.try_ and rest and took:
        s = statistics.mean(took) * len(rest) / max(a.at_once or 1, len(places(a.gpus, a.gpus_each)))
        print(f"\n{len(rest)} run{'s are' if len(rest) != 1 else ' is'} left: {span(s)}. The same command without --try continues from here.")
    if a.save:
        save(spec, rs, a.save)
    print("\n" + fold(printed(spec, rs, getattr(a, "all", False))) + f"\n\nWhat each run printed: {folder}")
    if any(r["state"] != "ok" and among(only, r["arm"], r["seed"]) for r in rs):
        sys.exit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run a program once for each variant and seed, and compare what comes out."); options(ap); a = ap.parse_args(); a.share = a.share or ("public" if a.publish else "local")      # nothing is sent before somebody says so
    main(a, site=SITE, key=os.environ.get("MODEL_EXPERIMENTS_KEY"))
