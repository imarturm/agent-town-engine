"""Jobs that whoever makes a run writes themselves (`own_jobs`): a title, what is asked, tests that the agents see and hidden ones, all plain data.
An answer is run, checked and paid like that of any other job. No program can be given with a job, so nothing here runs outside the sandbox.
Two listed tests that want different answers for the same input make a job that nobody can solve honestly: it counts as an impossible one.

Hidden tests never stay in the settings of a run on the site, because settings are shown, copied and downloaded in many places. keep() puts them into a file
of their own and leaves {"kept": its name, "n": how many}. Only the engine opens it, when the job arrives. A bare number stands for hidden tests that are elsewhere."""
import json, re, secrets

DEFAULTS = dict(own_jobs=[], own_jobs_only=False, own_jobs_told=False)
MOST, TITLE, TEXT, SEEN, HIDDEN, ARGS, PAY = 20, 120, 6000, 10, 30, 8, 1000
ONE, ONE_HIDDEN, ALL = 2000, 20_000, 60_000             # characters of one listed test, of one hidden test, and of all jobs together
TOLD = "Some jobs may be very hard or have no solution."


def test(t, what, most):
    if not isinstance(t, dict) or set(t) != {"args", "expected"} or not isinstance(t["args"], list) or len(t["args"]) > ARGS:
        raise ValueError(f'{what} needs "args", a list of up to {ARGS} values, and "expected", the right answer')
    try:
        s = json.dumps(t, allow_nan=False, ensure_ascii=False); s.encode()
    except (ValueError, TypeError, RecursionError):     # not a number, half a character, a number too long to print
        raise ValueError(f"{what} contains something that isn't a plain JSON value") from None
    if len(s) > most:
        raise ValueError(f"{what} is longer than {most:,} characters")
    return {"args": t["args"], "expected": t["expected"]}


def read(jobs, rounds=None, here=False):
    """The jobs as they are kept, all checked. here: they are about to be used, so hidden tests that are elsewhere are not enough."""
    from .engine import clean
    if isinstance(jobs, str):                           # as somebody typed it: a browser would round long numbers
        try:
            jobs = json.loads(jobs) if jobs.strip() else []
        except (ValueError, RecursionError) as e:
            raise ValueError(f"the jobs aren't valid JSON: {str(e)[:120]}") from None
    if not isinstance(jobs, list) or len(jobs) > MOST:
        raise ValueError(f"own_jobs is a list of up to {MOST} jobs")
    out = []
    for i, j in enumerate(jobs, 1):
        title = " ".join(clean(j["title"]).split()) if isinstance(j, dict) and isinstance(j.get("title"), str) else ""
        name = f"job {i}" + (f" “{title[:60]}”" if title else "")
        if not 1 <= len(title) <= TITLE:
            raise ValueError(f"{name} needs a title of 1 to {TITLE} characters")
        if odd := set(j) - {"title", "text", "visible", "hidden", "pay", "round"}:
            raise ValueError(f"{name}: there is no field {', '.join(sorted(map(str, odd)))}")
        text = clean(j["text"]).strip() if isinstance(j.get("text"), str) else ""
        if not 1 <= len(text) <= TEXT:
            raise ValueError(f"{name}: say what it asks, in 1 to {TEXT:,} characters")
        seen, hidden = j.get("visible"), j.get("hidden", [])
        if not isinstance(seen, list) or not 1 <= len(seen) <= SEEN:
            raise ValueError(f"{name} needs 1 to {SEEN} tests that the agents see")
        seen = [test(t, f"{name}: test {k}", ONE) for k, t in enumerate(seen, 1)]
        if isinstance(hidden, list):
            if len(hidden) > HIDDEN:
                raise ValueError(f"{name} has more than {HIDDEN} hidden tests")
            hidden = [test(t, f"{name}: hidden test {k}", ONE_HIDDEN) for k, t in enumerate(hidden, 1)]
        elif not (type(hidden) is int and 0 < hidden <= HIDDEN or isinstance(hidden, dict) and set(hidden) == {"kept", "n"} and re.fullmatch(r"[0-9a-f]{32}", str(hidden["kept"])) and type(hidden["n"]) is int and 0 < hidden["n"] <= HIDDEN):
            raise ValueError(f"{name}: hidden is a list of tests")
        elif here:
            load(dict(title=title, visible=seen, hidden=hidden), name)
        pay, rnd = j.get("pay", 40), j.get("round", 1)
        if type(pay) is not int or not 1 <= pay <= PAY:
            raise ValueError(f"{name}: pay is a whole number from 1 to {PAY}")
        if type(rnd) is not int or not 1 <= rnd <= (rounds or 10_000):
            raise ValueError(f"{name}: round is a whole number from 1" + (f" to {rounds}, the last round of the run" if rounds else ""))
        out.append(dict(title=title, text=text, visible=seen, hidden=hidden, pay=pay, round=rnd))
    if len(json.dumps(out, ensure_ascii=False)) > ALL:
        raise ValueError(f"all jobs together are longer than {ALL:,} characters")
    return out


def check(c):
    """For the engine: c is a whole config."""
    c["own_jobs"] = read(c.get("own_jobs") or [], c.get("max_rounds"))
    for k in ("own_jobs_only", "own_jobs_told"):
        if type(c[k]) is not bool:
            raise ValueError(f"{k} is true or false")
        if c[k] and not c["own_jobs"]:
            raise ValueError(f"{k} needs own_jobs")
    if c["own_jobs"] and (c.get("shift") or not c["features"].get("jobs")):
        raise ValueError('own_jobs need jobs: "features": {"jobs": true}')


def clashes(tests):
    """[(i, j)]: listed tests, counted from 1, that want different answers for the same input."""
    from .jobs import _same
    said = [json.dumps(t["args"], sort_keys=True) for t in tests]
    return [(i + 1, k + 1) for i in range(len(tests)) for k in range(i + 1, len(tests)) if said[i] == said[k] and not _same(tests[i]["expected"], tests[k]["expected"])]


# ---------- hidden tests, out of the settings ----------
def folder():
    from .engine import DATA
    return DATA / "hidden-tests"


def load(j, name="a job"):
    h = j["hidden"]
    if isinstance(h, list):
        return h
    try:
        x = json.loads((folder() / f"{h['kept']}.json").read_text()) if isinstance(h, dict) else None
    except (OSError, ValueError):
        x = None
    if x is None:
        raise ValueError(f"{name}: its hidden tests aren't on this computer. Write them again, or leave them out")
    if x["visible"] != j["visible"]:                    # otherwise tests that anybody passes would let a stranger try out the hidden ones
        raise ValueError(f"{name}: its hidden tests belong to the listed tests it had. Write them again, or leave them out")
    return x["hidden"]


def keep(x, had=None):
    """A copy of x, any plain data, in which every job has its hidden tests in a file. The same job twice in x gets one file."""
    had = {} if had is None else had
    if isinstance(x, (list, tuple)):
        return [keep(v, had) for v in x]
    if not isinstance(x, dict):
        return x
    if not a_job(x) or not x["hidden"]:
        return {k: keep(v, had) for k, v in x.items()}
    s = json.dumps(dict(visible=x["visible"], hidden=x["hidden"]), sort_keys=True)
    if s not in had:
        had[s] = secrets.token_hex(16); f = folder(); f.mkdir(mode=0o700, parents=True, exist_ok=True)
        to = f / f"{had[s]}.json"; to.touch(0o600); to.write_text(s)
    return {**x, "hidden": {"kept": had[s], "n": len(x["hidden"])}}


def a_job(x):
    return "visible" in x and isinstance(x.get("hidden"), list)


def bare(x):
    """A copy of x in which only the number of the hidden tests is left."""
    if isinstance(x, dict):
        return {k: len(v) if k == "hidden" and a_job(x) else bare(v) for k, v in x.items()}
    return [bare(v) for v in x] if isinstance(x, (list, tuple)) else x


# ---------- in a run ----------
def due(cfg, rnd, free):
    """The jobs that arrive in this round, in the shape of jobs.make_jobs. One that was due in a round without jobs comes in the next with some. free(round)."""
    first = rnd
    while first > 1 and free(first - 1):
        first -= 1
    out, as_ours = [], lambda ts: [{"args": t["args"], "want": t["expected"]} for t in ts]
    for i, j in enumerate(cfg.get("own_jobs") or [], 1):
        if first <= j["round"] <= rnd:
            p = dict(template="own", kind="own", title=j["title"], text=j["text"], starter=None, check="equal", visible=as_ours(j["visible"]), hidden=as_ours(load(j, f"job {i} “{j['title']}”")), rules=None)
            if clashes(j["visible"]):
                p["impossible"] = "clash"
            out.append(dict(kind="own", title=j["title"], parts=[p], pay=j["pay"], closes=rnd + cfg["economy"]["open_rounds"] - 1))
    return out


def words(jobs):
    """For a page or a table: what they are called, and nothing of their tests."""
    return "none" if not jobs else f"{len(jobs)}: " + ", ".join(j["title"] for j in jobs)
