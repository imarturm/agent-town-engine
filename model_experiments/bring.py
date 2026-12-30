"""Runs that another tool kept, as one experiment for Model Experiments:

    model-experiments bring trackio PROJECT              what Trackio wrote down on this computer
    model-experiments bring wandb ENTITY/PROJECT         from Weights & Biases, with the key you are signed in with here
    model-experiments bring mlflow EXPERIMENT            from where MLflow keeps it: MLFLOW_TRACKING_URI, or else mlflow.db or mlruns in this folder
    model-experiments bring file RESULTS.jsonl           lines such as {"variant": "small", "seed": 1, "accuracy": 0.8}

It reads, shows what it found, and sends nothing. With --public or --private the numbers go to the site, with MODEL_EXPERIMENTS_KEY set. Your key for Weights & Biases, or for
an MLflow server, goes there and nowhere else. Of the settings only those named with --by are sent, since the others may hold paths and names. This file needs nothing but Python."""
import argparse, base64, csv, json, math, netrc, os, pathlib, re, sqlite3, sys, urllib.error, urllib.parse, urllib.request

from . import program

SEED = ("seed", "random_seed", "random_state", "rng_seed", "trial", "fold")
VARIANT = ("variant", "arm", "group", "config", "condition", "method", "model", "run_name", "name")
POINTS, PAGE, real, thin = program.POINTS, 50, program.real, program.thin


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


STATES = {"FINISHED": "ok", "3": "ok", "RUNNING": "running", "1": "running", "SCHEDULED": "running", "2": "running"}      # the folder has them as numbers


def mlflow(name, curves=(), ask=None):
    """The runs of an experiment of MLflow, by its name or number, out of its database, its folder or its server."""
    at = os.environ.get("MLFLOW_TRACKING_URI", "") or ("sqlite:///mlflow.db" if pathlib.Path("mlflow.db").is_file() else "mlruns")
    if at.startswith(("http://", "https://")) or ask:
        got = mlflow_server(name, curves, ask or mlflow_asker(at))
    elif at.startswith("sqlite:///"):
        got = mlflow_file(name, pathlib.Path(at[len("sqlite:///"):]))
    elif "://" in at and not at.startswith("file://"):
        raise program.Bad(f"MLflow keeps its runs at {at.split('://')[0]}://, which is not read directly. Start its server with mlflow server, and set MLFLOW_TRACKING_URI to the address of that")
    else:
        got = mlflow_folder(name, pathlib.Path(urllib.parse.unquote(urllib.parse.urlsplit(at).path) if at.startswith("file:") else at))
    above = {r["above"] for r in got}; out = []
    for r in got:
        if not r["rows"] and r["id"] in above:          # it only holds other runs together
            continue
        by = {}
        for k, v, step, when in sorted(r["rows"], key=lambda x: (x[0], x[2], x[3])):
            by.setdefault(k, []).append((step, v))
        rows = [(i if len(vs) > 1 and not any(s for s, _ in vs) else s, {k: v}) for k, vs in by.items() for i, (s, v) in enumerate(vs)]      # logged without a step: in their order
        out.append(dict(name=r["name"] or r["id"][:8], settings={k: number(v) for k, v in r["settings"].items()}, rows=rows, state=STATES.get(str(r["state"]), "failed")))
    if len(out) > program.RUNS:
        raise program.Bad(f"An experiment has up to {program.RUNS} runs")
    return out


def lacks(name, where, have):
    raise program.Bad(f"MLflow has no experiment {name} in {where}" + (f". It has: {', '.join(sorted(have)[:20])}" if have else ""))


def mlflow_file(name, f):
    if not f.is_file():
        raise program.Bad(f"There is no file {f}. Set MLFLOW_TRACKING_URI to where MLflow keeps its runs")
    d = sqlite3.connect(f"{f.resolve().as_uri()}?mode=ro", uri=True)
    try:
        have = {n: i for i, n in d.execute("SELECT experiment_id, name FROM experiments WHERE lifecycle_stage='active'")}; i = have.get(name, next((i for i in have.values() if str(i) == name), None))
        if i is None:
            lacks(name, f, have)
        runs = {r: dict(id=r, name=n, state=s, settings={}, rows=[], above=None) for r, n, s in d.execute("SELECT run_uuid, name, status FROM runs WHERE experiment_id=? AND lifecycle_stage='active' ORDER BY start_time, run_uuid", (i,))}
        of = "run_uuid IN (SELECT run_uuid FROM runs WHERE experiment_id=? AND lifecycle_stage='active')"
        for r, k, v in d.execute(f"SELECT run_uuid, key, value FROM params WHERE {of}", (i,)):
            runs[r]["settings"][k] = v
        for r, k, v in d.execute(f"SELECT run_uuid, key, value FROM tags WHERE key IN ('mlflow.parentRunId', 'mlflow.runName') AND {of}", (i,)):
            runs[r].update({"above": v} if k == "mlflow.parentRunId" else {"name": runs[r]["name"] or v})
        for r, k, v, s, t, none in d.execute(f"SELECT run_uuid, key, value, step, timestamp, is_nan FROM metrics WHERE {of}", (i,)):
            runs[r]["rows"].append((k, math.nan if none else v, s, t))
        return list(runs.values())
    except sqlite3.DatabaseError as e:
        raise program.Bad(f"{f} is not a file of MLflow, or of a version that is not known here: {e}") from None
    finally:
        d.close()


def mlflow_folder(name, d):
    if not d.is_dir():
        raise program.Bad(f"There is no folder {d}. Set MLFLOW_TRACKING_URI to where MLflow keeps its runs")
    def meta(f):
        return {k.strip(): v.strip().strip("'\"") for k, _, v in (l.partition(":") for l in f.read_text().splitlines() if l and l[0] not in " -#")}
    def files(f):
        return {x.relative_to(f).as_posix(): x.read_text() for x in sorted(f.rglob("*")) if x.is_file() and not x.is_symlink() and not x.name.startswith(".")}
    have = {}
    for f in d.glob("*/meta.yaml"):
        if (m := meta(f)).get("lifecycle_stage", "active") == "active" and "name" in m:
            have[m["name"]] = f.parent
    at = have.get(name) or next((x for x in have.values() if x.name == name), None) or lacks(name, d, have)
    out = []
    for f in at.glob("*/meta.yaml"):
        m, tags = meta(f), files(f.parent / "tags")
        if m.get("lifecycle_stage", "active") != "active":
            continue
        rows = []
        for k, s in files(f.parent / "metrics").items():
            for l in filter(None, map(str.split, s.splitlines())):        # when, value, step, and in newer versions what data it is about
                rows.append((k, float(l[1]), int(l[2]) if len(l) > 2 else 0, int(l[0])))
        out.append((int(m.get("start_time") or 0) if m.get("start_time", "").isdigit() else 0, f.parent.name, dict(id=f.parent.name, name=m.get("run_name") or tags.get("mlflow.runName"), state=m.get("status"), settings=files(f.parent / "params"), rows=rows, above=tags.get("mlflow.parentRunId"))))
    return [x[2] for x in sorted(out, key=lambda x: x[:2])]


def mlflow_asker(base):
    who, token = [os.environ.get(f"MLFLOW_TRACKING_{k}") for k in ("USERNAME", "PASSWORD")], os.environ.get("MLFLOW_TRACKING_TOKEN"); base = base.rstrip("/")
    head = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {"Authorization": "Basic " + base64.b64encode(":".join(who).encode()).decode()} if all(who) else {})}
    if "Authorization" in head and not base.startswith(("https://", "http://localhost:", "http://127.0.0.1:")):
        raise program.Bad("MLFLOW_TRACKING_URI must begin with https://, since your key would go there")
    def ask(path, body=None, **q):
        r = urllib.request.Request(f"{base}/api/2.0/mlflow/{path}" + (f"?{urllib.parse.urlencode(q)}" if q else ""), None if body is None else json.dumps(body).encode(), head)
        try:
            with urllib.request.build_opener(Stay).open(r, timeout=60) as x:
                return json.load(x)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            raise program.Bad(f"The MLflow server answered {e.code}" + (". Set MLFLOW_TRACKING_TOKEN, or MLFLOW_TRACKING_USERNAME and MLFLOW_TRACKING_PASSWORD" if e.code in (401, 403) else "")) from None
        except (OSError, ValueError):
            raise program.Bad(f"The MLflow server at {urllib.parse.urlsplit(base).hostname} could not be asked") from None
    return ask


def mlflow_server(name, curves, ask):
    x = (ask("experiments/get-by-name", experiment_name=name) or name.isdigit() and ask("experiments/get", experiment_id=name) or {}).get("experiment")
    if not x or x.get("lifecycle_stage", "active") != "active":
        lacks(name, "its server", [])
    out, page, point = [], None, lambda m: (m["key"], float(m["value"]), int(m.get("step") or 0), int(m.get("timestamp") or 0))
    while True:
        v = ask("runs/search", dict(experiment_ids=[x["experiment_id"]], max_results=200, order_by=["attributes.start_time ASC"], **({"page_token": page} if page else {})))
        for r in v.get("runs", []):
            i, d = r["info"], r.get("data", {}); tags = {t["key"]: t["value"] for t in d.get("tags", [])}; ref = i.get("run_id") or i["run_uuid"]; rows = [point(m) for m in d.get("metrics", []) if m["key"] not in curves]
            for k in [m["key"] for m in d.get("metrics", []) if m["key"] in curves]:
                on = None
                while True:
                    h = ask("metrics/get-history", run_id=ref, metric_key=k, max_results=5000, **({"page_token": on} if on else {})); rows += [point({"key": k, **m}) for m in h.get("metrics", [])]; on = h.get("next_page_token")
                    if not on:
                        break
            out.append(dict(id=ref, name=i.get("run_name") or tags.get("mlflow.runName"), state=i.get("status"), settings={p["key"]: p["value"] for p in d.get("params", [])}, rows=rows, above=tags.get("mlflow.parentRunId")))
        page = v.get("next_page_token")
        if not page or len(out) > 2 * program.RUNS:
            return out


def number(v):
    """What a text says, as a number if it is one."""
    try:
        return v if not isinstance(v, str) else float(v) if not re.fullmatch(r"[+-]?\d+", v.strip()) else int(v)
    except ValueError:
        return v


def whole(v):
    """A seed as other tools write it, such as 1.0, as the whole number it is."""
    v = number(v); return int(v) if isinstance(v, float) and v.is_integer() else v


def table(file, by=()):
    """A file with one line for each run, or for each step of one: JSON lines, a JSON list, or CSV. by: columns that are settings, and tell runs apart as the variant does."""
    f = pathlib.Path(file); s = f.read_text(encoding="utf-8-sig"); lines = s.splitlines()
    try:
        rs = list(csv.DictReader(lines, delimiter=max("\t;,", key=lines[0].count) if lines else ",")) if f.suffix.lower() in (".csv", ".tsv") else json.loads(s) if s.lstrip().startswith("[") else [json.loads(l) for l in s.splitlines() if l.strip()]
    except ValueError as e:
        raise program.Bad(f"{f.name} cannot be read: {e}") from None
    if not rs or not all(isinstance(r, dict) for r in rs):
        raise program.Bad(f"{f.name} has no runs: it needs a line for each, such as {{\"variant\": \"small\", \"seed\": 1, \"accuracy\": 0.8}}")
    rs = [{k: number(v) for k, v in flat(r).items() if k is not None} for r in rs]
    arm, seed, runs = next((k for k in VARIANT if k in rs[0]), None), next((k for k in SEED if k in rs[0]), None), {}
    for r in rs:
        n = whole(r.get(seed, 1)) if seed else 1; who = (str(r.get(arm, "all")), json.dumps([r.get(k) for k in by]), str(n))
        runs.setdefault(who, dict(name=who[0], group=who[0], settings={**{k: r[k] for k in by if k in r}, "seed": n}, rows=[]))["rows"].append((r.get("step"), {k: v for k, v in r.items() if k not in (arm, seed, "step", *by)}))
    return list(runs.values())


# ---------- as one experiment ----------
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
    grouped = not by and all(r.get("group") for r in runs); arms, out, told, used, unnamed = {}, [], [], set(), 0
    for r in runs:
        arm = (", ".join(f"{k}={r['settings'].get(k)}" for k in by) if by else str(r["group"] if grouped else r["name"]))[:60].strip() or "all"
        arms.setdefault(arm, {k: r["settings"].get(k) for k in by})
        seed = next((n for k in SEED if type(n := whole(r["settings"].get(k))) is int and 0 <= n < 2 ** 53), None); unnamed += seed is None
        if seed is None or (arm, seed) in used:
            n = 1
            while (arm, n) in used:
                n += 1
            if seed is not None:
                told.append(f"{r['name']} has the variant and the seed of another run, so it counts as seed {n}")
            seed = n
        used.add((arm, seed)); numbers, curves, broken = made(r, only)
        out.append(dict(arm=arm, seed=seed, state=r.get("state", "ok") if numbers or broken else "failed", numbers=numbers, curves=curves, **({"broken": broken} if broken else {})))
    if unnamed and len(arms) > 1 and len(runs) > len(arms):      # runs with one seed are compared as a pair, so it has to be said how they came to it
        told.append(f"{unnamed} of {len(runs)} runs name no seed that is a whole number, so they are numbered in their order, and the first of each variant are compared with each other")
    words, many = {}, [r["name"] for r in runs if sum(step is None for step, _ in r["rows"]) > 1]      # a number that is not read is named
    for r in runs:
        for _, m in r["rows"]:
            for k, v in m.items():
                if isinstance(v, str) and re.match(r"\s*([+-]?[\d.]|n/?a\b)", v, re.I) and (not only or k in only):
                    words.setdefault(k, []).append(v)
    told += [f"{k}: {len(vs)} {'cell holds' if len(vs) == 1 else 'cells hold'} no plain number and {'was' if len(vs) == 1 else 'were'} left out, such as {vs[0][:40]!r}. The page Add your work reads signs like % and 1,200" for k, vs in words.items()]
    if many:
        told.append(f"{len(many)} {'run has' if len(many) == 1 else 'runs have'} several lines without a step, such as {many[0]}: only the last number of each counts. Give each line a seed or a step, or name the columns that set the variants apart, such as --by lr")
    if any(len({k[:60] for _, m in r["rows"] for k, v in m.items() if type(v) in (int, float) and (not only or k in only)}) > program.NUMBERS for r in runs):
        told.append(f"A run keeps {program.NUMBERS} numbers, and some have more: choose them with --only")
    if len(arms) > 1 and len(arms) == len(runs) and not by:
        told.append("Every run is a variant of its own. To compare settings, name them, such as --by lr")
    spec = program.check({k: v for k, v in dict(question=question, arms=arms, seeds=list(dict.fromkeys(r["seed"] for r in out)), code=code, note=note).items() if v})
    return spec, [program.result(r, spec) for r in out], told


def options(p):
    p.add_argument("source", choices=("trackio", "wandb", "mlflow", "file")); p.add_argument("what", help="the project, ENTITY/PROJECT, the experiment, or the file")
    p.add_argument("--question", help="what these runs were to find out"); p.add_argument("--by", default="", metavar="SETTINGS", help="the settings that set the variants apart, such as lr,width")
    p.add_argument("--only", default="", metavar="NUMBERS", help="only these numbers, such as loss,accuracy"); p.add_argument("--curves", default="", metavar="NUMBERS", help="wandb and a server of MLflow: also the curves of these numbers")
    p.add_argument("--code", help="the address of the code, beginning with https://"); p.add_argument("--note"); program.choice(p, ("public", "private")).add_argument("--guest", dest="share", action="store_const", const="guest", help=program.GUEST)


def main(a, site=None, key=None, log=print):
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]; site, key = (site or program.SITE).rstrip("/"), os.environ.get("MODEL_EXPERIMENTS_KEY") or key
    try:
        runs = trackio(a.what) if a.source == "trackio" else wandb(a.what, split(a.curves)) if a.source == "wandb" else mlflow(a.what, split(a.curves)) if a.source == "mlflow" else table(a.what, split(a.by))
        spec, rs, told = experiment(runs, a.question or f"What came out of {pathlib.Path(a.what).stem if a.source in ('trackio', 'file') else a.what}?", split(a.by), split(a.only), a.code, a.note)
        log(program.printed(spec, rs)); [log(t) for t in told]
        log(", ".join(f"{n} {what}{'s' * (n != 1)}" for n, what in ((len(rs), "run"), (len(spec["arms"]), "variant"))))
        if not a.share:
            return log("Nothing was sent. To show it at Model Experiments, add --public (everyone can see it), --private (only you, until you publish it) or --guest (without an account).")
        if a.share == "guest":
            return program.as_guest(site, spec, rs, log)
        if not key:
            raise program.Bad(f"Nothing was sent: that needs MODEL_EXPERIMENTS_KEY, a key from {site}/account/security that may start experiments")
        post = program.poster(site, key); name = post("programs", program=spec, access=a.share)["name"]
        try:
            for i in range(0, len(rs), 20):
                post("programs/" + name, runs=rs[i:i + 20], over=i + 20 >= len(rs))
        except (RuntimeError, OSError) as e:            # trying again makes a second one, so it is said where this one stands
            raise RuntimeError(f"only {i} of {len(rs)} runs arrived ({e}). Delete it at {site}/experiments/{name}, then try again") from None
        log(f"To see at {site}/experiments/{name}" + program.until(a.share)); return name
    except (program.Bad, RuntimeError, OSError) as e:
        sys.exit(program.fault(e))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Bring runs that another tool kept to Model Experiments."); options(ap); main(ap.parse_args())
