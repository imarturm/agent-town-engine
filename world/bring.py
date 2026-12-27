"""Runs that another tool kept, as one experiment for Agent Town:

    python -m world bring trackio PROJECT              what Trackio wrote down on this computer
    python -m world bring wandb ENTITY/PROJECT         from Weights & Biases, with the key you are signed in with here
    python -m world bring file RESULTS.jsonl           lines such as {"variant": "small", "seed": 1, "accuracy": 0.8}

It reads, shows what it found, and sends nothing. With --send the numbers go to the site, with AGENT_TOWN_SITE and AGENT_TOWN_KEY set. Your key for Weights & Biases goes to Weights & Biases
and nowhere else. Of the settings only those named with --by are sent, since the others may hold paths and names. This file needs nothing but Python."""
import argparse, base64, csv, json, math, netrc, os, pathlib, re, sqlite3, sys, urllib.error, urllib.parse, urllib.request

from . import program

SEED = ("seed", "random_seed", "random_state", "rng_seed", "trial", "fold")
VARIANT = ("variant", "arm", "group", "config", "condition", "method", "model", "run_name", "name")
POINTS, PAGE = program.POINTS, 50


def real(v):
    return type(v) in (int, float) and math.isfinite(v)


def flat(x, under=""):
    """{"a": {"b": 1}} becomes {"a.b": 1}."""
    out = {}
    for k, v in (x or {}).items():
        out.update(flat(v, f"{under}{k}.") if isinstance(v, dict) else {under + str(k): v})
    return out


# ---------- where the runs are ----------
def trackio(project):
    """[{name, settings, rows: [(step, {name: number})]}] out of the file that Trackio keeps for a project."""
    folder = pathlib.Path(os.environ.get("TRACKIO_DIR") or pathlib.Path(os.environ.get("HF_HOME") or pathlib.Path.home() / ".cache/huggingface") / "trackio")
    f = pathlib.Path(project) if project.endswith(".db") else folder / f"{project}.db"
    if not f.is_file():
        have = sorted(x.stem for x in folder.glob("*.db"))
        raise program.Bad(f"Trackio has no project {project} in {folder}" + (f". It has: {', '.join(have[:20])}" if have else ""))
    d = sqlite3.connect(f"{f.resolve().as_uri()}?mode=ro", uri=True)
    try:
        cols = {r[1] for r in d.execute("PRAGMA table_info(metrics)")}
        if not {"run_name", "step", "metrics"} <= cols:
            raise program.Bad(f"{f} is not a file of Trackio, or of a version that is not known here")
        key = "run_id" if "run_id" in cols else "run_name"; runs = {}
        for i, name, step, m in d.execute(f"SELECT {key}, run_name, step, metrics FROM metrics ORDER BY id"):
            runs.setdefault(i, dict(name=name, settings={}, rows=[]))["rows"].append((step, flat(json.loads(m))))
        kept = {r[1] for r in d.execute("PRAGMA table_info(configs)")}
        if "config" in kept:
            for i, c in d.execute(f"SELECT {key if key in kept else 'run_name'}, config FROM configs"):
                if i in runs:
                    runs[i]["settings"] = flat(json.loads(c))
        return list(runs.values())
    finally:
        d.close()


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):                     # a key goes to the site it is for and nowhere else
        return None


def asker():
    base = os.environ.get("WANDB_BASE_URL", "https://api.wandb.ai").rstrip("/"); key = os.environ.get("WANDB_API_KEY")
    if not base.startswith(("https://", "http://localhost:", "http://127.0.0.1:")):
        raise program.Bad("WANDB_BASE_URL must begin with https://")
    if not key:
        try:
            key = (netrc.netrc().authenticators(urllib.parse.urlsplit(base).hostname) or (None,) * 3)[2]
        except (OSError, netrc.NetrcParseError):
            pass
    if not key:
        raise program.Bad("You are not signed in to Weights & Biases here. Run: wandb login")
    head = {"Content-Type": "application/json", "Authorization": "Basic " + base64.b64encode(f"api:{key}".encode()).decode()}

    def ask(query, **given):
        r = urllib.request.Request(base + "/graphql", json.dumps(dict(query=query, variables=given)).encode(), head)
        try:
            with urllib.request.build_opener(Stay).open(r, timeout=60) as x:
                v = json.load(x)
        except urllib.error.HTTPError as e:
            raise program.Bad(f"Weights & Biases answered {e.code}" + (". Its key was not accepted" if e.code in (401, 403) else "")) from None
        except (OSError, ValueError):
            raise program.Bad("Weights & Biases could not be asked") from None
        if v.get("errors") or not v.get("data"):
            raise program.Bad("Weights & Biases refused the question: " + str((v.get("errors") or [{}])[0].get("message", "no answer"))[:200])
        return v["data"]
    return ask


RUNS = """query Runs($project: String!, $entity: String!, $cursor: String, $n: Int!) { project(name: $project, entityName: $entity) { runs(first: $n, after: $cursor) {
  edges { node { name displayName state group config summaryMetrics } } pageInfo { hasNextPage endCursor } } } }"""
CURVE = """query Curve($project: String!, $entity: String!, $name: String!, $specs: [JSONString!]!) { project(name: $project, entityName: $entity) { run(name: $name) { sampledHistory(specs: $specs) } } }"""


def wandb(path, curves=(), ask=None):
    entity, _, project = path.partition("/")
    if not re.fullmatch(r"[\w.-]+", entity) or not re.fullmatch(r"[\w. -]+", project):
        raise program.Bad("Name the project as ENTITY/PROJECT")
    ask, out, cursor = ask or asker(), [], None
    while True:
        p = ask(RUNS, project=project, entity=entity, cursor=cursor, n=PAGE)["project"]
        if not p:
            raise program.Bad(f"Weights & Biases knows no project {path} that you may open")
        for e in p["runs"]["edges"]:
            n = e["node"]; load = lambda s: json.loads(s) if isinstance(s, str) and s else s or {}
            said = {k: v["value"] if isinstance(v, dict) and "value" in v else v for k, v in load(n["config"]).items() if k != "_wandb"}
            settings = flat(said); rows = [(None, {k: v for k, v in flat(load(n["summaryMetrics"])).items() if not k.startswith("_")})]
            for k in curves:                            # one question for each, because it only gives the steps that have all the names that are asked for
                got = ((ask(CURVE, project=project, entity=entity, name=n["name"], specs=[json.dumps(dict(keys=["_step", k], samples=POINTS))])["project"] or {}).get("run") or {}).get("sampledHistory") or [[]]
                rows = [(r["_step"], {k: r[k]}) for r in got[0] if real(r.get("_step")) and k in r] + rows
            out.append(dict(name=n["displayName"] or n["name"], group=n["group"], settings=settings, rows=rows, state={"finished": "ok", "running": "running"}.get(n["state"], "failed")))
        if len(out) > program.RUNS:
            raise program.Bad(f"An experiment has up to {program.RUNS} runs")
        if not p["runs"]["pageInfo"]["hasNextPage"]:
            return out
        cursor = p["runs"]["pageInfo"]["endCursor"]


def table(file):
    """A file with one line for each run, or for each step of one: JSON lines, a JSON list, or CSV."""
    f = pathlib.Path(file); s = f.read_text(encoding="utf-8-sig"); lines = s.splitlines()
    try:
        rs = list(csv.DictReader(lines, delimiter=max("\t;,", key=lines[0].count) if lines else ",")) if f.suffix.lower() in (".csv", ".tsv") else json.loads(s) if s.lstrip().startswith("[") else [json.loads(l) for l in s.splitlines() if l.strip()]
    except ValueError as e:
        raise program.Bad(f"{f.name} cannot be read: {e}") from None
    if not rs or not all(isinstance(r, dict) for r in rs):
        raise program.Bad(f"{f.name} has no runs: it needs a line for each, such as {{\"variant\": \"small\", \"seed\": 1, \"accuracy\": 0.8}}")
    def number(v):
        try:
            return v if not isinstance(v, str) else float(v) if not re.fullmatch(r"[+-]?\d+", v.strip()) else int(v)
        except ValueError:
            return v
    rs = [{k: number(v) for k, v in flat(r).items() if k is not None} for r in rs]
    arm, seed, runs = next((k for k in VARIANT if k in rs[0]), None), next((k for k in SEED if k in rs[0]), None), {}
    for r in rs:
        who = (str(r.get(arm, "all")), r.get(seed, 1) if seed else 1)
        runs.setdefault(who, dict(name=who[0], group=who[0], settings={"seed": who[1]}, rows=[]))["rows"].append((r.get("step"), {k: v for k, v in r.items() if k not in (arm, seed, "step")}))
    return list(runs.values())


# ---------- as one experiment ----------
def thin(c):
    return c if len(c) <= POINTS else [c[round(i * (len(c) - 1) / (POINTS - 1))] for i in range(POINTS)]


def made(run, only=()):
    """(numbers, curves, names whose last value was none)"""
    last, curves = {}, {}
    for step, m in run["rows"]:
        for k, v in m.items():
            k = k[:60]
            if type(v) not in (int, float) or only and k not in only:
                continue
            last[k] = v
            if real(step) and real(v):
                curves.setdefault(k, {})[step] = v
    names = list(last)[:program.NUMBERS]; ok = {k: last[k] for k in names if real(last[k])}
    long = [k for k in names if len(curves.get(k, ())) > 1][:program.CURVES]
    return ok, {k: thin([[s, v] for s, v in sorted(curves[k].items())]) for k in long}, [k for k in names if k not in ok]


def experiment(runs, question, by=(), only=(), code=None, note=None):
    """(the experiment, its runs, what to tell). Runs are of one variant if the settings in by are the same, or else if they are in one group, or have one name."""
    if not runs:
        raise program.Bad("There are no runs in it")
    lack = [k for k in by if not any(k in r["settings"] for r in runs)]
    if lack:
        raise program.Bad(f"No run has a setting called {lack[0]}. There are: {', '.join(sorted({k for r in runs for k in r['settings']}))[:400]}")
    grouped = not by and all(r.get("group") for r in runs); arms, out, told, used = {}, [], [], set()
    for r in runs:
        arm = (", ".join(f"{k}={r['settings'].get(k)}" for k in by) if by else str(r["group"] if grouped else r["name"]))[:60].strip() or "all"
        arms.setdefault(arm, {k: r["settings"].get(k) for k in by})
        seed = next((r["settings"][k] for k in SEED if type(r["settings"].get(k)) is int and 0 <= r["settings"][k] < 2 ** 53), None)
        if seed is None or (arm, seed) in used:
            n = 1
            while (arm, n) in used:
                n += 1
            if seed is not None:
                told.append(f"{r['name']} has the variant and the seed of another run, so it counts as seed {n}")
            seed = n
        used.add((arm, seed)); numbers, curves, broken = made(r, only)
        out.append(dict(arm=arm, seed=seed, state=r.get("state", "ok") if numbers or broken else "failed", numbers=numbers, curves=curves, **({"broken": broken} if broken else {})))
    words, many = {}, [r["name"] for r in runs if sum(step is None for step, _ in r["rows"]) > 1]      # a number that is not read is named
    for r in runs:
        for _, m in r["rows"]:
            for k, v in m.items():
                if isinstance(v, str) and re.match(r"\s*([+-]?[\d.]|n/?a\b)", v, re.I) and (not only or k in only):
                    words.setdefault(k, []).append(v)
    told += [f"{k}: {len(vs)} {'cell holds' if len(vs) == 1 else 'cells hold'} no plain number and {'was' if len(vs) == 1 else 'were'} left out, such as {vs[0][:40]!r}. The page Add your work reads signs like % and 1,200" for k, vs in words.items()]
    if many:
        told.append(f"{len(many)} {'run has' if len(many) == 1 else 'runs have'} several lines without a step, such as {many[0]}: only the last number of each counts. Give each line a seed or a step")
    if any(len({k[:60] for _, m in r["rows"] for k, v in m.items() if type(v) in (int, float) and (not only or k in only)}) > program.NUMBERS for r in runs):
        told.append(f"A run keeps {program.NUMBERS} numbers, and some have more: choose them with --only")
    if len(arms) > 1 and len(arms) == len(runs) and not by:
        told.append("Every run is a variant of its own. To compare settings, name them, such as --by lr")
    spec = program.check({k: v for k, v in dict(question=question, arms=arms, seeds=list(dict.fromkeys(r["seed"] for r in out)), code=code, note=note).items() if v})
    return spec, [program.result(r, spec) for r in out], told


def options(p):
    p.add_argument("source", choices=("trackio", "wandb", "file")); p.add_argument("what", help="the project, ENTITY/PROJECT, or the file")
    p.add_argument("--question", help="what these runs were to find out"); p.add_argument("--by", default="", metavar="SETTINGS", help="the settings that set the variants apart, such as lr,width")
    p.add_argument("--only", default="", metavar="NUMBERS", help="only these numbers, such as loss,accuracy"); p.add_argument("--curves", default="", metavar="NUMBERS", help="wandb: also the curves of these numbers")
    p.add_argument("--code", help="the address of the code, beginning with https://"); p.add_argument("--note"); p.add_argument("--send", action="store_true", help="show it at Agent Town"); p.add_argument("--private", action="store_true", help="only you can open it there")


def main(a, site=None, key=None, log=print):
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]; site, key = (site or os.environ.get("AGENT_TOWN_SITE", "")).rstrip("/"), key or os.environ.get("AGENT_TOWN_KEY")
    try:
        runs = trackio(a.what) if a.source == "trackio" else wandb(a.what, split(a.curves)) if a.source == "wandb" else table(a.what)
        spec, rs, told = experiment(runs, a.question or f"What came out of {pathlib.Path(a.what).stem if a.source != 'wandb' else a.what}?", split(a.by), split(a.only), a.code, a.note)
        log(program.printed(spec, rs)); [log(t) for t in told]
        log(f"{len(rs)} runs, {len(spec['arms'])} variants")
        if not a.send:
            return log("Nothing was sent. Add --send to show it at Agent Town.")
        if not site or not key:
            raise program.Bad("Nothing was sent: that needs AGENT_TOWN_SITE, the address of the site, and AGENT_TOWN_KEY, a key from your account there that may start experiments")
        post = program.poster(site, key); name = post("programs", program=spec, access="private" if a.private else "public")["name"]
        for i in range(0, len(rs), 20):
            post("programs/" + name, runs=rs[i:i + 20], over=i + 20 >= len(rs))
        log(f"To see at {site}/experiments/{name}"); return name
    except (program.Bad, RuntimeError, OSError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Bring runs that another tool kept to Agent Town."); options(ap); main(ap.parse_args())
