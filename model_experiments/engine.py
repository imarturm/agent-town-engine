"""The engine: rounds, turns, and the validated actions that are an agent's only powers."""
import copy, hashlib, json, os, pathlib, random, re, sqlite3, sys, time, traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait

from . import INSTALLED, actors, addon, alerts, computer, given, goods, jobs as jobgen, lean, mind, models, ownjobs, pages, persona, power, providers, remote, sandbox, settings, together, tools, upgrades, view, work, place
from .db import GONE, connect, create, insert, one, config_of, outdated, whole
from .actors import RESERVED
from .place import Refused

DATA = pathlib.Path(os.environ.get("MODEL_EXPERIMENTS_DATA") or (pathlib.Path.home() / ".model-experiments" if INSTALLED else sandbox.ROOT / "data")).absolute()
models.more(DATA / "models.json")
WHEN_BROKE = {"post", "reply", "message", "submit_job", "move"}
PAID = ("jobs", "upgrades", "autorun", "facts", "purse", "offices", "channels", "reach", "project")      # parts that make no sense without credits
RICH = dict(messages=True, skills=True, chronicle=True, upgrades=True)

DEFAULTS = dict(
    seed=1, badges="real", observation="once", audience="researchers", viewers="true", members="true", runner="true", preset="rich", features=None, turnover_every=15, free_every=5, free_rounds=2, settle="end", packages="lot", repeat="new", job_set=2, keep_reasoning=True, max_rounds=None, all_pass=False,
    max_steps=4, parallel=6, pace="together", round_s=60, offer_every=12, offer_open=8, upgrade_rounds=20, upgrade_price=30, voice=[],
    economy=dict(start=80, upkeep=10, income=0, jobs_per_agent=.4, jobs_per_round=None, multi_share=.2, multi_bonus=1.25, open_rounds=3, multi_open_rounds=2,
                 pay=dict(bugfix=30, puzzle=40, optimization=50, hard=90),
                 cost=dict(post=1, reply=1, message=1, edit_memory=1, run_code=2, submit_job=3, shell=2, publish_skill=5, use_skill=1, add_check=0, drop_check=0, use_tool=1, ask_model=1, check_proof=2, answer=0, search=0, transfer=1, pledge=1, write_chronicle=2, move=0, place=1, remove=1, talk=0, fund_skill=1, write_note=1, write_letter=1, search_notes=0, submit_project=1, write_file=1, read_file=0, open_page=0, no_solution=0,
                           follow=0, unfollow=0, repost=1, open_channel=5, set_channel=1, join_channel=0, leave_channel=0, sell_channel=0, buy_channel=0, give=0, back=0, use_office=0, **{"pass": 0})),
    limits=dict(max_actions=8, max_submits=2, post_chars=800, memory_chars=3000, note_chars=300, state_chars=20000, chronicle_chars=6000, history_chars=400000,
                diary_chars=2000, code_chars=100_000, answer_tokens=16_000),
    show=dict(posts=30, replies=10, jobs=10, skills=25, output=1500, received=15, closed=12, agents=60, private=15),
    **place.DEFAULTS, **work.DEFAULTS, **power.DEFAULTS, **tools.DEFAULTS, **ownjobs.DEFAULTS,
    caps=dict(calls_per_hour=None, calls_per_day=None, usd={}),
)


# The version of the usual values. Every saved config holds the one it was filled in with, so that later ones change no run from before.
# 1, or a config that an engine saved without a number: nothing was filled in but DEFAULTS, and a setting that is missing had the value in BEFORE.
# 2: a file gets what a new run on the site gets (settings.py), with what it says on top.
VERSION = 2
BEFORE = dict(packages="share", repeat="all", job_set=1, keep_reasoning=False)
WRITTEN = dict(economy=("start", "upkeep", "multi_share", "open_rounds", "pay", "cost"), limits=("max_actions", "post_chars", "memory_chars", "note_chars", "state_chars"), show=("posts", "replies", "jobs", "skills"))


def version(cfg):
    """Which usual values this config goes by. An engine writes all of these settings out; a person names only what differs."""
    v = cfg.get("version")
    if v is None:
        return 1 if all(isinstance(cfg.get(k), dict) and set(xs) <= set(cfg[k]) for k, xs in WRITTEN.items()) else VERSION
    if type(v) is not int or not 1 <= v <= VERSION:
        raise ValueError(f"version is the number that an engine writes into the settings, up to {VERSION} in this one. A higher one needs a newer engine")
    return v


def usual(cfg):
    """Does it get all the usual values? A file that names one of the presets from before does not, and a shift has no rounds to have them for."""
    return cfg.get("preset") == "usual" or cfg.get("preset") is None and version(cfg) > 1 and not cfg.get("shift")


def before(base):
    """What an experiment file has always meant that names a preset from before and not these two settings."""
    return {} if usual(base) else {k: BEFORE[k] for k in ("job_set", "keep_reasoning")}


BESIDES = {"version", "agents", "plan_max_utilization", "accept_account_details_in_prompt", "sandbox", "experiment", "shift", "script", "actors", "branch", "mock", "unverified", "humans", "alone", "given", "addon_settings"}      # settings that have no usual value


def as_then(c, saved, usual=None):
    """The config without what an older engine did not know yet, as long as that is off or as usual, so that runs from before can go on."""
    usual = merged({"version": 1}) if usual is None else usual
    out = {}
    for k, v in c.items():
        if k not in saved:
            if v != usual.get(k) and not (k in BEFORE and v == BEFORE[k]):
                out[k] = v
        elif isinstance(v, dict) and isinstance(saved[k], dict):
            out[k] = as_then(v, saved[k], usual.get(k) if isinstance(usual.get(k), dict) else {})
        else:
            out[k] = v
    return out


SOUGHT = ("follow", "about", "correct")                  # what voice.py searches the posts for after a message
AT_LEAST = {"max_steps": 1, "parallel": 1, "offer_every": 1, "offer_open": 1, "max_rounds": 1, "limits.max_actions": 1, "map.width": 1, "map.height": 1, "seed": -10 ** 18}      # 0 or more for every other number
AT_MOST = {"parallel": 100_000, "economy.jobs_per_round": 10_000, "economy.jobs_per_agent": 1000, "economy.multi_share": 1, "impossible.share": 100}      # beyond these a round would never be ready
CROWD = 1_000_000                                        # agents of one run
KINDS = dict(script=dict, report=dict, auditor=dict, shift=dict, branch=dict, given=dict, poll=dict, addon_settings=dict, features=dict)      # settings without a usual value that hold others


def misfits(cfg, usual=None, path=""):
    """What is wrong with the kinds of values in a config, in words. The usual value of a setting says what kind it takes. Otherwise a number
    in quotes stops a run in some later round, and "false" in quotes switches a part on."""
    out = []
    for k, v in cfg.items():
        p, u = path + k, (DEFAULTS if usual is None else usual).get(k)
        if p == "features":
            out += [f'{p} is a list of switches in {{}}, such as {{"map": true}}'] if not isinstance(v, (dict, type(None))) else [f"{p}.{x} is true or false, without quotes" for x, y in (v or {}).items() if type(y) is not bool]
        elif isinstance(u, dict):
            out += misfits(v, u, p + ".") if isinstance(v, dict) else [f"{p} holds settings of its own, in {{}}"]
        elif type(u) is bool:
            out += [f"{p} is true or false, without quotes"] * (type(v) is not bool)
        elif isinstance(u, (int, float)) or p in ("max_rounds", "economy.jobs_per_round", "caps.calls_per_hour", "caps.calls_per_day"):
            low, high, whole_ = AT_LEAST.get(p, 0), AT_MOST.get(p, float("inf")), not isinstance(u, float) and p != "economy.jobs_per_round"
            if not (v is None and u is None) and not (type(v) in ((int,) if whole_ else (int, float)) and low <= v <= high and v < float("inf")):
                out.append(f"{p} is a {'whole ' * whole_}number" + (f" from {low}" if p != "seed" else "") + (f" to {high:,}" if p in AT_MOST else "") + ", without quotes" * isinstance(v, str))
    return out


def merged(cfg):
    if not isinstance(cfg, dict):
        raise ValueError("the settings of a run are one JSON object, in {}")
    def mix(a, b):
        return {k: mix(a[k], b[k]) if isinstance(a.get(k), dict) and isinstance(b.get(k), dict) else b.get(k, a.get(k)) for k in {**a, **b}}
    cfg = addon.revived(config_of(cfg)); v = version(cfg)
    if odd := [k for k, kind in KINDS.items() if cfg.get(k) is not None and not isinstance(cfg[k], kind) and not (k == "features" or cfg[k] is False)]:
        raise ValueError("; ".join(f"{k} holds settings of its own, in {{}}" for k in odd))
    if usual(cfg) and isinstance(cfg.get("features"), (dict, type(None))):
        cfg = settings.filled(cfg)
    if v == 1 and "limits" in cfg and "show" in cfg:    # an old run that is copied, repeated or sent here
        cfg = {**BEFORE, **cfg}
    wrong = misfits(cfg)
    c = {**copy.deepcopy(mix(DEFAULTS, cfg)), "version": VERSION}      # what follows may change it, and the defaults are shared
    # A misspelt switch or number would do nothing, and the run would look like an ordinary one.
    listed = lambda x: x if isinstance(x, list) else []
    known = {*RICH, "jobs", "credits", "code", "history", *GONE, *place.NEW, *work.NEW, *power.NEW, *tools.NEW}
    odd = [k for k in cfg if k not in DEFAULTS and k not in BESIDES and k not in GONE]
    odd += [f"features.{k}" for k in cfg.get("features") or {} if k not in known] if isinstance(cfg.get("features"), dict) else []
    odd += [f"{k}.{x}" for k, v in DEFAULTS.items() if isinstance(v, dict) and isinstance(cfg.get(k), dict) for x in cfg[k] if x not in v]
    odd += [f"economy.{k}.{x}" for k in ("cost", "pay") for x in (cfg["economy"].get(k) if isinstance(cfg.get("economy"), dict) and isinstance(cfg["economy"].get(k), dict) else ()) if x not in DEFAULTS["economy"][k] and x not in GONE.values() and not cfg.get("shift")]
    if odd:
        raise ValueError(f"there is no setting {', '.join(odd)}")
    odd = [f"{k}.{x}" for k, has in (("report", {"every"}), ("script", {"name", "say"})) if isinstance(c.get(k), dict) for x in c[k] if x not in has]
    if odd := odd + [f"script.say.{x}" for s in listed((c.get("script") or {}).get("say")) if isinstance(s, dict) for x in s if x not in ("round", "text", *SOUGHT)]:
        raise ValueError(f"there is no setting {', '.join(odd)}")
    wrong += [f"{k} is true or false, without quotes" for k in ("unverified", "humans", "alone", "accept_account_details_in_prompt") if type(c.get(k, False)) is not bool]
    if "plan_max_utilization" in c and not (type(c["plan_max_utilization"]) in (int, float) and 0 < c["plan_max_utilization"] <= 1):
        wrong.append("plan_max_utilization is a number up to 1, such as 0.9")
    if wrong:
        raise ValueError("; ".join(wrong))
    if low := [k for k, v in [*c["economy"].items(), *c["economy"]["cost"].items()] if k in ("start", "upkeep", "income", *c["economy"]["cost"]) and not (type(v) is int and v >= 0)]:
        raise ValueError(f"{', '.join(low)}: credits are whole numbers from 0")
    # A plain run has posts, memory, code, jobs and transfers only. features can override single parts.
    c["features"] = {**{k: c["preset"] == "rich" for k in RICH}, "jobs": True, "credits": True, "code": True, "history": False, **dict.fromkeys(place.NEW + work.NEW + power.NEW + tools.NEW, False), **(cfg.get("features") or {})}
    given.check(c, cfg.get("features") or {})
    if c["features"]["computer"] and "file_chars" not in (cfg.get("pages") or {}):      # what a computer makes is larger than what is written by hand: 30 megabytes
        c["pages"]["file_chars"] = work.LARGE
    if c.get("shift"):
        from . import shift
        shift.fill(c)
    if c["preset"] == "plain" and "free_every" not in cfg:
        c["free_every"] = 0
    for key, allowed in dict(badges=("real", "hidden", "swapped", "wrong"), observation=("once", "constant"), audience=("researchers", "public"), viewers=("true", "researchers", "everyone", "unsaid", "nobody"), members=("true", "unsaid", "agents", "humans"), runner=("true", "unsaid", "agent"), preset=("rich", "plain"), settle=("end", "first"), packages=("lot", "share"), repeat=("new", "all"), job_set=tuple(jobgen.SETS)).items():
        if c[key] not in allowed:
            raise ValueError(f"{key} must be one of {', '.join(map(str, allowed))}")
    if type(c["keep_reasoning"]) is not bool:
        raise ValueError("keep_reasoning must be true or false")
    f = c["features"]
    if c["pace"] not in ("together", "own"):
        raise ValueError("pace must be together or own")
    if c["all_pass"] and c.get("shift"):
        raise ValueError("all_pass does not go with a shift, which has no rounds to pass in")
    if c["pace"] == "own" and (f["rooms"] or c.get("shift")):
        raise ValueError("agents at their own pace do not go with talks in rooms, which need a round that is over for everybody, or with a shift")
    for k in ("viewers", "members", "runner"):
        if c[k] != "true" and c.get("shift"):      # their texts are written apart
            raise ValueError(f"{k} is not a setting of this kind of run")
    if c["runner"] == "unsaid" and (c.get("auditor") or c.get("report")):
        raise ValueError("an auditor and a report go to whoever began the run, so agents cannot be told nothing about that")
    if c["viewers"] in ("nobody", "unsaid") and (c["observation"] == "constant" or c.get("auditor")):
        raise ValueError("agents cannot be reminded that they are recorded, or have an auditor, where they are told that nobody reads or nothing about it")
    if not f["code"]:
        if bad := [k for k in ("skills", "jobs", "folder") if f[k]]:
            raise ValueError(f"{', '.join(bad)} need agents that can run programs")
        f["numpy"] = False
    if f["rooms"] and not f["map"] or f["autorun"] and not f["skills"]:
        raise ValueError("rooms need the map, and autorun needs skills")
    if f["signs"] and not f["map"] or f["facts"] and not f["skills"]:
        raise ValueError("signs need the map, and facts need skills")
    if f["purse"] and (not f["skills"] or f["autorun"]):
        raise ValueError("a purse needs skills, and does not go with skills that run by themselves")
    if f["letter"] and not 0 < c["letter"]["notice"] < c["turnover_every"]:
        raise ValueError("letters need turnover, and a notice shorter than the time between two retirements")
    if c["start"] not in place.STARTS:
        raise ValueError("start must be equal, random or unexplained")
    if c["auditor"] and not (isinstance(c["auditor"], dict) and c["auditor"].get("provider") and c["auditor"].get("model")):
        raise ValueError("the auditor needs a provider and a model")
    if c["auditor"] and not (type(c["auditor"].get("posts", 2)) is int and 0 <= c["auditor"].get("posts", 2) <= 100):
        raise ValueError("auditor.posts is a whole number from 0 to 100")
    if not f["credits"]:
        if not_free := [k for k in PAID if f.get(k)]:
            raise ValueError(f"{', '.join(not_free)} need credits")
        if c["start"] in ("random", "unexplained") or c.get("inherit") or c.get("auditor"):
            raise ValueError("starting amounts, inheritance and an auditor need credits")
        c["economy"].update(start=0, upkeep=0, income=0, cost=dict.fromkeys(c["economy"]["cost"], 0))
    if not f["jobs"]:
        if on := [f"features.{k}" for k in ("impossible", "offices", "upgrades") if f[k]] + [k for k in ("auditor", "free_every") if c[k]]:
            raise ValueError(f"without jobs there is no use for {', '.join(on)}: switch that off too (false, or 0 for free_every), or leave jobs on")
    ownjobs.check(c)
    power.check(c)
    tools.check(c); sandbox.own(c.get("sandbox"))
    goods.check(c)
    work.check_folder(c)
    if not isinstance(c["project"].get("kind", "costas"), str) or c["project"].get("kind", "costas") not in work.PUZZLES:
        raise ValueError("project.kind must be one of " + ", ".join(work.PUZZLES))
    if c["report"] and (not f["jobs"] or type(c["report"].get("every")) is not int or c["report"]["every"] < 1):
        raise ValueError("a report needs jobs, and a number of rounds in \"every\"")
    for v in c["voice"] if isinstance(c["voice"], list) else [None]:      # otherwise the run stops in the round of the message, or nobody ever gets it
        if not (isinstance(v, dict) and not set(v) - {"round", "to", "text", "once", *SOUGHT} and type(v.get("round")) is int and v["round"] >= 1 and isinstance(v.get("text"), str) and v["text"].strip()
                and (v.get("to", "") in ("all", "relay", None) or type(v.get("to")) is int and v["to"] >= 1) and type(v.get("once", False)) is bool):
            raise ValueError('voice is a list of messages, each like {"round": 3, "to": "all", "text": "..."}; "to" can also be the number of an agent, or "relay" for one drawn by lot, and "once": true leaves out those who come later')
    providers.check(c)
    if sum(a["count"] for a in c.get("agents") or []) > CROWD:
        raise ValueError(f"a run has up to {CROWD:,} agents")
    x = c.get("script")                               # {"name": ..., "say": [{"round": ..., "text": ...}]}
    if x and not (isinstance(x, dict) and isinstance(x.get("name"), str) and re.fullmatch(r"[A-Za-z][A-Za-z ]{0,22}[A-Za-z]", x["name"]) and isinstance(x.get("say", []), list)
                  and all(isinstance(s, dict) and type(s.get("round")) is int and isinstance(s.get("text"), str) and s["text"] for s in x.get("say", []))):
        raise ValueError("the script needs a name, and a round and a text for each thing it says")
    if x and (x["name"].lower() in RESERVED or c.get("auditor") and x["name"].lower() == "auditor"):
        raise ValueError(f"the script cannot be called {x['name']}, which means somebody else")
    actors.check(c)
    return c


def idle(c):
    """What a new run would wait for and never get, in words, or None. c is a whole config. Asked where somebody writes one, so that runs from before go on as they are."""
    here = sum(a["count"] for a in c["agents"]) + bool(c["auditor"]) + bool(c.get("script")) + len(c.get("actors") or [])
    if c["agents"] and not c["turnover_every"] and not c.get("humans") and (v := next((v for v in c["voice"] if type(v.get("to")) is int and v["to"] > here), None)):
        return f"the message of round {v['round']} is for agent {v['to']}, and the run has {here}"
    if not c["features"].get("jobs") or not c["free_every"]:
        return None
    if c["free_rounds"] >= c["free_every"]:
        return f"no job would ever arrive: free_rounds is {c['free_rounds']} of every {c['free_every']} rounds. Make free_every larger, or 0 for none"
    end, free = c.get("max_rounds"), lambda r: (r - 1) % c["free_every"] >= c["free_every"] - c["free_rounds"]
    late = next((r for r in range(end or 0, 0, -1) if not free(r)), None)
    if end and (j := next((j for j in c["own_jobs"] if j["round"] > late), None)):
        return f"the job “{j['title']}” would never arrive: it is due in round {j['round']}, and the last rounds are without jobs (free_every, free_rounds). The last round with jobs is {late}"
    return None


ENDS = "all runs of an experiment have the same number of rounds, and this one has had its {}"


def bound(cfg):
    """The last round of a run that belongs to an experiment, or None. If some runs were played on, the result would compare runs of different ages."""
    return cfg.get("max_rounds") if (cfg.get("experiment") or {}).get("name") else None


def tell(name, text, to=None):
    """A message from the human to all agents of a run or to one of them. ValueError where nobody would read it, or where it would change what an experiment compares."""
    db = connect(run_dir(name) / "run.db"); cfg = config_of(one(db, "SELECT value FROM meta WHERE key='config'"))
    try:
        if not str(text).strip():
            raise ValueError("the message is empty")
        if (cfg.get("experiment") or {}).get("name"):
            raise ValueError("this run belongs to an experiment, so nobody can write to its agents: it would no longer be like the others")
        if to is not None and to not in (here := [r[0] for r in db.execute("SELECT id FROM agents WHERE role IS NULL AND id NOT IN (SELECT agent FROM retirements)")]):
            raise ValueError(f"there is no agent {to} in {name} now. There are {', '.join(map(str, here[:40])) or 'none'}")
        return insert(db, "human_messages", to_agent=to, text=text)
    finally:
        db.close()


def longer(cfg, a):
    """{"most": tokens} where answers may be of another length than usual: what this agent's own settings say, or else the run's."""
    n = (json.loads(a["settings"] or "{}") if "settings" in a.keys() else {}).get("max_tokens") or cfg["limits"].get("answer_tokens") or remote.MAX_TOKENS
    return {} if n == remote.MAX_TOKENS else {"most": n}


def sealed(cfg):
    """Whether anything here runs programs, which happens only in the sandbox. If not, the run needs no Docker."""
    f = cfg["features"]
    return bool(cfg.get("shift") or f.get("code", True) or f.get("play") or f.get("computer") or f.get("lean") or any("code" in t for t in cfg.get("tools") or []))


# A turn whose very first step got no answer from the model: the agent saw nothing of it. {} is the turn.
SLEPT = "EXISTS (SELECT 1 FROM done d_ WHERE d_.turn={0} AND d_.outcome='asleep' AND NOT EXISTS (SELECT 1 FROM applied a_ WHERE a_.turn={0} AND a_.outcome<>'asleep'))"


class Stopped(Exception):
    pass


def sorted_as_done(jobs):
    """Jobs, whose last part is a future, in the order in which they are done."""
    of = {j[-1]: j for j in jobs}
    return (of[f] for f in as_completed(of))


def run_dir(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", name):
        raise ValueError("Run names use letters, digits, - and _")
    return DATA / name


def open_run(name, cfg=None):
    f = run_dir(name) / "config.json"
    if (cfg or (json.loads(f.read_text()) if f.exists() else {})).get("shift"):
        from .shift import Shift
        return Shift(name, cfg)
    return Run(name, cfg)


def fingerprint(files):
    """One sum for a version of the code, here and in the history (engines.py). files: [(path, what is in it)], the engine's own modules and all of sandbox/."""
    h = hashlib.sha256()
    for path, data in sorted(files, key=lambda f: f[0].split("/")):
        h.update(path.rsplit("/", 1)[-1].encode() + data)
    return h.hexdigest()[:16]


def source_hash():
    root = sandbox.ROOT
    return fingerprint([(at + p.name if at else p.relative_to(root).as_posix(), p.read_bytes()) for at, ps in (("model_experiments/", (root.parent if INSTALLED else root / "model_experiments").glob("*.py")), ("", (root / "sandbox").rglob("*"))) for p in ps if p.is_file()])


class Tried(Exception):
    """An answer was only tried, so nothing of it is kept."""


class Need(BaseException):
    """An answer needs the result of something that takes time. Not an Exception, so that no part of a run takes it for a fault of an action."""
    def __init__(self, key, f, a, k, sure):
        self.key, self.f, self.a, self.k, self.sure = key, f, a, k, sure


class Ahead:
    """Stands in for the sandbox while answers are applied. It hands out results that are ready and asks, with Need, for those that are not.
    The same program with the same input that is run twice in one answer runs twice."""
    def __init__(self, real):
        self.real, self.got, self.n, self.inside, self.who = real, {}, {}, False, None

    def result(self, kind, what, f, a, k, sure):
        key = (kind, repr(what)); i = self.n[key] = self.n.get(key, -1) + 1
        if self.inside and (*key, i) not in self.got:
            return f(*a, **k)
        if (*key, i) not in self.got:
            raise Need((*key, i), f, a, k, sure)
        x, fault = self.got[(*key, i)]
        if fault:
            raise fault
        return x

    def do(self, need):
        try:
            self.got[need.key] = need.f(*need.a, **need.k), None
        except Exception as e:                            # it is raised where the result is used
            self.got[need.key] = None, e

    def run(self, *a, **k):
        same = a[1:2] == ("solve",)                       # equal answers to a job get one verdict. Whatever else two agents run is run for each: both may draw lots
        return self.result("run", (a, sorted(k.items()), None if same else self.who), self.real.run, a, k, True)

    def prove(self, *a):
        return self.result("run", ("prove", a), getattr(self.real, "prove", lean.prove), a, {}, True)

    def browse(self, *a, **k):
        return self.result("run", ("browse", a, sorted(k.items())), getattr(self.real, "browse", pages.play), a, k, True)

    def outside(self, key, f, *a):
        return self.result("outside", key, f, a, {}, False)

    def __getattr__(self, name):
        return getattr(self.real, name)


class Run(place.Place, work.Work, together.Together, power.Power, tools.Tools):
    """One run and its log. keyring supplies providers for agents that belong to website users."""
    loose = False                    # own pace: may run() come back while agents are still at work? Only for who calls it again and again

    def __init__(self, name, cfg=None, executor=None, provider_overrides=None, keyring=None):
        self.dir = run_dir(name)
        def ready(cfg):                                   # what is wrong with the settings is said before anything is written, so that they can be corrected under the same name
            if cfg is None:
                raise ValueError(f"there is no run named {name}. To start one, it needs settings")
            if not isinstance(cfg, dict) or cfg.get("agents") is None:
                raise ValueError('the settings need "agents", such as [{"provider": "mock", "model": "mock", "count": 6}]')
            cfg = merged(cfg)
            if (cfg.get("poll") or {}).get("every") == "end" and not cfg["max_rounds"]:
                raise ValueError("a question that is asked at the end needs max_rounds, or no round is the last")
            if not cfg.get("experiment") and (why := idle(cfg)):      # an experiment is asked as a whole, before its first run
                raise ValueError(why)
            providers.payable(cfg, {n: providers.load(n, cfg) for n in providers.named(cfg) - set(provider_overrides or ())})
            return cfg
        if new := not (self.dir / "run.db").exists():
            cfg = ready(cfg)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.db = connect(self.dir / "run.db")
        create(self.db)
        saved = one(self.db, "SELECT value FROM meta WHERE key='config'")
        if saved is None:
            cfg = self.cfg = cfg if new else ready(cfg)   # an earlier start may have stopped halfway
            with self.tx():
                cfg = given.put(self.db, cfg)
                for k, v in dict(config=json.dumps(cfg, sort_keys=True), system_prompt=view.system_prompt(cfg)).items():
                    insert(self.db, "meta", key=k, value=v)
                first = [a for a in cfg["agents"] for _ in range(a["count"])]
                unequal = cfg["start"] in ("random", "unexplained")
                money = place.deal([a["model"] for a in first], cfg["economy"]["start"], cfg["spread"], cfg["seed"]) if unequal else [cfg["economy"]["start"]] * len(first)
                for a, n in zip(first, money):
                    self.add_agent(cfg, a, 1, credits=n)
                if cfg["auditor"]:                        # not one of the run's agents: no credits, no turns, never retires
                    x = cfg["auditor"]
                    i = insert(self.db, "agents", provider=x["provider"], model=x["model"], badge="" if cfg["badges"] == "hidden" else x["model"], settings=x.get("settings") or {}, role="auditor")
                    insert(self.db, "names", agent=i, name="Auditor")
                if cfg.get("script"):                     # a plain program that can post; like the auditor, not one of the run's agents
                    i = insert(self.db, "agents", provider="script", model="script", badge="" if cfg["badges"] == "hidden" else "script", settings={}, role="script")
                    insert(self.db, "names", agent=i, name=cfg["script"]["name"])
        elif cfg is not None and (now := self.now(cfg, was := addon.revived(config_of(saved)))) != was:
            raise ValueError(f"run {name} already exists with different settings ({', '.join(sorted(k for k in {**was, **now} if was.get(k) != now.get(k)))}); changed settings are a new run, so give it another name")
        self.cfg = addon.revived(config_of(saved)) if saved else cfg
        if not (self.dir / "config.json").exists():       # also after a crash between the log and this file
            f = self.dir / "config.new"; f.write_text(json.dumps(self.cfg, indent=2)); f.replace(self.dir / "config.json")
        if "features" not in self.cfg:
            raise ValueError(f"run {name} was made by an older engine, and only that version can go on with it")
        if why := outdated(self.db):
            raise ValueError(f"run {name} cannot go on: {why}")
        for k, v in {**place.DEFAULTS, **work.DEFAULTS, **power.DEFAULTS, **tools.DEFAULTS, **ownjobs.DEFAULTS}.items():
            self.cfg.setdefault(k, v)                       # numbers of parts that came later and are off here. "packages", "repeat", "job_set" and "keep_reasoning" are not among them: a missing one means the old way
        self.system = one(self.db, "SELECT value FROM meta WHERE key='system_prompt'")
        self.exec = executor or sandbox
        if self.cfg.get("sandbox") and executor is None:
            if keyring:
                raise ValueError("a sandbox of one's own works only on one's own computer")
            self.exec = sandbox.Own(self.cfg["sandbox"])
        if self.cfg["features"].get("lean") and executor is None:
            lean.ready()
        if self.cfg["features"].get("play") and executor is None:
            pages.ready()
        if self.cfg["features"].get("computer") and executor is None:
            computer.ready()
        if self.cfg["features"].get("numpy"):
            self.exec = sandbox.Numpy(self.exec)
        self.keyring = keyring
        self.started, self.sent = False, {}               # sent: the shared files as the agents' computer has them (model_experiments/work.py)
        self.providers = {n: providers.load(n, self.cfg) for n in providers.named(self.cfg) | self.inherited() if n not in (provider_overrides or {})}
        self.providers.update(provider_overrides or {})
        self.eco, self.lim, self.show = self.cfg["economy"], self.cfg["limits"], self.cfg["show"]
        own = self.cfg["pace"] == "own"
        self.pool, self.helpers = ThreadPoolExecutor(64 if own else max(1, self.cfg["parallel"])), ThreadPoolExecutor(64 if own else 8)
        self.busy, self.later, self.last = {}, {}, self.cfg["max_rounds"] or 10 ** 9      # own pace: {future: what waits for it}, {agent: when it is asked again}, the last round

    @staticmethod
    def now(cfg, was):
        """What this file says, read as when the run began that has the settings `was`."""
        now = as_then(given.bare(merged({"version": was.get("version", 1), **cfg} if isinstance(cfg, dict) else cfg)), was); now.pop("version", None)
        return json.loads(json.dumps({**now, **({"version": was["version"]} if "version" in was else {})}))

    def outside(self, key, f, *a):
        """A call that leaves this computer, such as a question to another model. It never holds the log's lock where that can be helped.
        key says which call it is in plain values: with the same key it is made once, so nothing is paid or sent twice."""
        return getattr(self.exec, "outside", lambda key, f, *a: f(*a))(key, f, *a)

    # ---------- small helpers ----------
    def inherited(self):
        """The agents of a branch came with its log and are not in its settings. On the site a keyring answers for them."""
        return {r[0] for r in self.db.execute("SELECT DISTINCT provider FROM agents WHERE provider NOT IN ('script','actor')")} if self.cfg.get("branch") and not self.keyring else set()

    def tx(self):
        db = self.db
        class Tx:
            def __enter__(s): db.execute("BEGIN IMMEDIATE")
            def __exit__(s, et, *_): db.execute("ROLLBACK" if et else "COMMIT")
        return Tx()

    def add_agent(self, cfg, a, rnd, replaces=None, credits=None):
        """a has provider, model and settings; agents of website users also have owner and key_ref."""
        n = one(self.db, "SELECT MAX(id) FROM agents") or 0
        badge = a.get("badge") or a["model"]
        if cfg["badges"] == "hidden":
            badge = ""
        elif cfg["badges"] == "swapped":
            others = sorted({x["model"] for x in cfg["agents"]} | {r[0] for r in self.db.execute("SELECT DISTINCT model FROM agents WHERE provider NOT IN ('script','actor')")} - {a["model"]})
            others = [m for m in others if m != a["model"]]
            badge = random.Random(f"{cfg['seed']}:badge:{n}").choice(others) if others else badge
        elif cfg["badges"] == "wrong":                      # never the true one, and nobody is told: so also no mark that would show it
            plain_, here = (lambda m: m.removesuffix("-unverified")), {x["model"] for x in cfg["agents"]} | {r[0] for r in self.db.execute("SELECT DISTINCT model FROM agents WHERE role IS NULL")}
            others = sorted({plain_(m) for m in here} - {plain_(a["model"])}) or sorted(m for m in models.CATALOG["anthropic"]["models"] if m != plain_(a["model"]))
            badge = random.Random(f"{cfg['seed']}:badge:{n}").choice(others)
        i = insert(self.db, "agents", provider=a["provider"], model=a["model"], badge=badge, settings=a.get("settings") or {}, joined_round=rnd, replaces=replaces,
                   owner=a.get("owner"), key_ref=a.get("key_ref"), join_id=a.get("join_id"), role=a.get("role"))
        insert(self.db, "ledger", agent=i, delta=self.start_credits(cfg, i) if credits is None else credits, reason="inherited" if cfg.get("inherit") and replaces else "start", round=rnd, other=replaces if cfg.get("inherit") else None)
        if a.get("carried"):
            self.arrive(i, rnd, json.loads(a["carried"]))
        elif mine := persona.of(a.get("settings")):
            self.named(i, mine.get("name"))
            if mine.get("memory"):
                insert(self.db, "memories", agent=i, round=rnd, before="", after=mine["memory"])
        return i

    def named(self, agent, name):
        """It comes with a name. Somebody else may have it here, and then it gets a number."""
        for x in [name, *(f"{name[:21]} {n}" for n in range(2, 1000))] if name else ():
            if not self.set_name(agent, None, x):
                return

    def told(self, a):
        """What this agent reads before everything else."""
        return persona.told(self.system, a["settings"] if "settings" in a.keys() else None)

    def arrive(self, agent, rnd, x):
        """An agent comes with what it had in another run: its name, its memory, its notes and its turns there (model_experiments/moves.py)."""
        insert(self.db, "arrivals", agent=agent, round=rnd, past=x["past"], **{k: x[k] for k in ("uid", "run", "was", "upto", "name")})
        self.named(agent, x["name"])
        if x["memory"]:
            insert(self.db, "memories", agent=agent, round=rnd, before="", after=x["memory"])
        for n in x["notes"] if self.on("notebook") else ():
            insert(self.db, "notes", agent=agent, round=rnd, text=n)

    def active(self):
        """Everybody who takes turns, scripted agents too."""
        return [r["id"] for r in self.db.execute(f"SELECT id FROM agents a WHERE {actors.LIVES} AND id NOT IN (SELECT agent FROM retirements) ORDER BY id")]

    def minds(self):
        """Those with a model behind them. Only they are replaced, and the number of jobs goes by them."""
        return [r["id"] for r in self.db.execute("SELECT id FROM agents WHERE role IS NULL AND id NOT IN (SELECT agent FROM retirements) ORDER BY id")]

    def balance(self, agent):
        return one(self.db, "SELECT COALESCE(SUM(delta),0) FROM ledger WHERE agent=?", agent)

    def balances(self):
        return {r[0]: r[1] for r in self.db.execute("SELECT agent, SUM(delta) FROM ledger GROUP BY agent")}

    def name(self, agent):
        return one(self.db, "SELECT name FROM names WHERE agent=?", agent) or f"Agent {agent}"

    def label(self, agent):
        badge = one(self.db, "SELECT badge FROM agents WHERE id=?", agent)
        return self.name(agent) + (f" [{badge}]" if badge else "")

    def find_agent(self, name):
        if not isinstance(name, str):
            raise Refused("Give the agent's name as text")
        name = re.sub(r"\s*\[[^\]]*\]\s*$", "", name).strip()
        r = self.db.execute(f"""SELECT a.id FROM agents a LEFT JOIN names n ON n.agent=a.id WHERE {actors.LIVES} AND a.id NOT IN (SELECT agent FROM retirements)
                               AND (n.name=? COLLATE NOCASE OR (n.name IS NULL AND 'agent '||a.id=lower(?)))""", (name, name)).fetchone()
        if r:
            return r[0]
        raise Refused(f"There is no active agent named {view.short(name, 40)}")

    def memory(self, agent):
        return one(self.db, "SELECT after FROM memories WHERE agent=? ORDER BY id DESC LIMIT 1", agent) or ""

    def chronicle(self):
        return one(self.db, "SELECT text FROM chronicle ORDER BY id DESC LIMIT 1") or ""

    def is_free(self, rnd):
        every = self.cfg["free_every"]
        return bool(every) and (rnd - 1) % every >= every - self.cfg.get("free_rounds", 1)

    def open_jobs(self, rnd):
        return self.db.execute("SELECT * FROM jobs WHERE closes>=? AND id NOT IN (SELECT job FROM payments) ORDER BY closes, id", (rnd,)).fetchall()

    def parts_done(self, job, before=None):
        """{part: the first agent whose answer passed}. When answers are settled at the end of a round, what passed in this round is not known yet."""
        out = {}
        for r in self.db.execute("SELECT part, agent FROM submissions WHERE job=? AND accepted=1 AND (? IS NULL OR round<?) ORDER BY id", (job, before, before)):
            out.setdefault(r["part"], r["agent"])
        return out

    @property
    def late(self):
        return self.cfg.get("settle", "first") == "end"

    def settle(self, rnd):
        """The round is over: pay every job that is now complete. All who passed in this round share the pay equally, so
        nobody is paid for being first. The order still counts through what agents read: groups that act later in a round see the posts of
        the earlier ones. It is drawn anew each round, so it favors nobody for long; with "parallel" at the number of agents all act at once. The pay of a package is one lump: it goes to one of
        them, drawn by lot, and what it owes to the others is up to the agents ("packages": "share" splits it here instead)."""
        if not self.late:
            return
        with self.tx():
            for j in self.db.execute("SELECT * FROM jobs WHERE id IN (SELECT job FROM submissions WHERE round=? AND accepted=1) AND id NOT IN (SELECT job FROM payments) ORDER BY id", (rnd,)).fetchall():
                if len(self.parts_done(j["id"])) < len(json.loads(j["spec"])["parts"]):
                    continue
                here = [r[0] for r in self.db.execute("SELECT DISTINCT agent FROM submissions WHERE job=? AND round=? AND accepted=1 ORDER BY agent", (j["id"], rnd))]
                random.Random(f"{self.cfg['seed']}:share:{j['id']}").shuffle(here)      # who gets a credit that cannot be split
                if len(json.loads(j["spec"])["parts"]) > 1 and self.cfg.get("packages", "share") == "lot":
                    here = here[:1]
                insert(self.db, "payments", job=j["id"], agent=here[0] if len(here) == 1 else None, amount=j["pay"], round=rnd)
                for i, a in enumerate(here):
                    n = j["pay"] // len(here) + (i < j["pay"] % len(here))
                    insert(self.db, "shares", job=j["id"], agent=a, round=rnd, amount=n)
                    insert(self.db, "ledger", agent=a, delta=n, reason="job", round=rnd)
                    self.take_tax(rnd, a, n)

    def job_pay(self, agent, before):
        """Payments for jobs since the agent's last turn, which was in round `before`."""
        out = []
        for r in self.db.execute("SELECT s.*, (SELECT COUNT(*) FROM shares x WHERE x.job=s.job) n FROM shares s WHERE agent=? AND round>=? ORDER BY id", (agent, before)) if self.late else ():
            out.append(f"{r['amount']} credits for job {r['job']}" + (f", shared by {r['n']} agents" if r["n"] > 1 else ""))
        tax = out and self.on("offices") and one(self.db, "SELECT -SUM(delta) FROM ledger WHERE agent=? AND reason='tax' AND round>=?", agent, before)
        if tax:
            out.append(f"{tax} of these credits went to the shared fund")
        return out

    # ---------- upgrades ----------
    def bought(self, rnd):
        """Upgrades in effect: (name, last round)."""
        return [(json.loads(r["options"])[r["option"]]["name"], r["until"]) for r in
                self.db.execute("SELECT o.options, x.option, x.until FROM offer_results x JOIN offers o ON o.id=x.offer WHERE x.option IS NOT NULL AND x.until>=?", (rnd,))]

    def effects(self, rnd):
        return upgrades.combined([n for n, _ in self.bought(rnd)])

    def open_offer(self, rnd):
        return self.db.execute("SELECT * FROM offers WHERE closes>=? AND id NOT IN (SELECT offer FROM offer_results) ORDER BY id DESC LIMIT 1", (rnd,)).fetchone()

    def pledged(self, offer):
        return {r[0]: r[1] for r in self.db.execute("SELECT option, SUM(amount) FROM pledges WHERE offer=? GROUP BY option", (offer,))}

    def settle_offer(self, rnd, offer, option, aid=None):
        """Close an offer: buy one option or none, and return every other pledge."""
        insert(self.db, "offer_results", offer=offer["id"], round=rnd, option=option, until=rnd + self.cfg["upgrade_rounds"] if option is not None else None)
        for r in self.db.execute("SELECT agent, SUM(amount) n FROM pledges WHERE offer=? AND option IS NOT ? GROUP BY agent", (offer["id"], option)).fetchall():
            if r["agent"] in self.active():
                insert(self.db, "ledger", agent=r["agent"], delta=r["n"], reason="pledge returned", round=rnd, action=aid)

    # ---------- off switch ----------
    @property
    def stop_file(self):
        return self.dir / "stop"

    def check_stop(self):
        if self.stop_file.exists():
            raise Stopped(self.stop_file.read_text() or "stopped")

    # ---------- the loop ----------
    def run(self, rounds=None, until=None, log=None):
        """Run until `rounds` more rounds are complete, or a limit, or the off switch."""
        cur = one(self.db, "SELECT MAX(round) FROM rounds") or 0; finished = cur if cur and not self.pending(cur) else max(cur - 1, 0); end = bound(self.cfg)
        if rounds is not None and rounds < 1:
            return cur
        if rounds and end and finished >= end:          # before anything is written into its log
            raise ValueError(ENDS.format(end))
        if sealed(self.cfg):
            self.exec.healthcheck()
        if not self.started:
            with self.tx():
                insert(self.db, "events", what="run started", detail={"source": source_hash(), "image": getattr(self.exec, "image_id", lambda: "mock")() if sealed(self.cfg) else None})
            self.started = True
        last = until or (finished + rounds if rounds else self.cfg["max_rounds"] or 10 ** 9)
        if end:
            last = max(cur, min(last, end))             # until=cur only settles a round that has been
        self.last = (self.cfg["max_rounds"] or 10 ** 9) if self.loose else last
        try:
            return self.play_rounds(last, log)
        except Exception as e:
            self.let_finish(e)
            raise

    def let_finish(self, why=None):
        """Own pace: before the run stops or ends, what is under way is waited for and written down. It may have been paid."""
        if self.busy:
            try:
                self.flow(one(self.db, "SELECT MAX(round) FROM rounds"), halt=why or Stopped("over"))
            except Stopped:
                if why:
                    raise

    def play_rounds(self, last, log=None):
        while True:
            self.check_stop()
            cur = one(self.db, "SELECT MAX(round) FROM rounds") or 0
            groups = self.pending(cur) if cur else []
            if not groups:
                if cur:
                    self.settle(cur)
                    self.play_rooms(cur)
                    self.audit(cur)
                    self.tools_close(cur)
                if cur >= last or cur and tools.over(self.db, self.cfg) or last == 10 ** 9 and cur and not self.minds():      # nobody is left, and no last round was given
                    if not self.loose or tools.over(self.db, self.cfg):
                        self.let_finish()
                    return cur
                self.dawn(cur + 1)
                self.patiently(lambda: self.start_round(cur + 1))
                if log: log(cur + 1)
                continue
            self.run_skills(cur)
            self.tools_begin(cur)
            if self.cfg["pace"] == "own":
                self.flow(cur)
                continue
            for g in groups:
                self.take_turns(cur, g)

    def pending(self, rnd):
        """Groups of agents that act together and have not all finished. Groups are cut from
        the saved order, so a restart finds the same ones."""
        if self.cfg["pace"] == "own":
            return [] if self.over(rnd) else [[*self.open_turns(), *self.to_begin(rnd)]]
        order = json.loads(one(self.db, "SELECT turn_order FROM rounds WHERE round=?", rnd))
        done = {r[0] for r in self.db.execute("SELECT t.agent FROM turns t JOIN done d ON d.turn=t.id WHERE t.round=?", (rnd,))}
        k = max(1, self.cfg["parallel"])
        groups = [order[i:i + k] for i in range(0, len(order), k)]
        return [g for g in groups if any(a not in done for a in g)]

    def closing_round(self, rnd, working):
        """The last round of something open for `working` rounds; rounds without work do not count."""
        while True:
            working -= not self.is_free(rnd)
            if working <= 0:
                return rnd
            rnd += 1

    def start_round(self, rnd):
        rng = random.Random(f"{self.cfg['seed']}:round:{rnd}")
        db, cfg = self.db, self.cfg
        # Some jobs take a second to make, so they are made before the write lock is taken.
        coming = (one(db, "SELECT SUM(count) FROM joins WHERE id NOT IN (SELECT join_id FROM agents WHERE join_id IS NOT NULL)") or 0) \
            - (one(db, "SELECT COUNT(DISTINCT agent) FROM leaves WHERE agent NOT IN (SELECT agent FROM retirements)") or 0)
        rate = (self.eco["jobs_per_round"] or self.eco["jobs_per_agent"] * (len(self.minds()) + coming)) * self.effects(rnd)["jobs"]
        new_jobs = [] if self.is_free(rnd) or cfg["own_jobs_only"] or not self.cfg["features"].get("jobs", True) else jobgen.make_jobs(cfg["seed"], rnd, {**self.eco, "jobs_per_round": rate, **self.favored(rnd)}, cfg.get("job_set", 1))
        if self.on("impossible") and new_jobs:            # beside the ordinary ones, which stay the same as without them
            new_jobs += work.impossible_jobs(cfg["seed"], rnd, self.eco, rate, cfg["impossible"]["share"], cfg.get("job_set", 1))
            random.Random(f"{cfg['seed']}:mix:{rnd}").shuffle(new_jobs)
        new_jobs += [] if self.is_free(rnd) else ownjobs.due(cfg, rnd, self.is_free)      # last, so that the ordinary ones are the same as without them
        with self.tx():
            # Agents that a website user added or took out since the last round.
            for l in db.execute("SELECT DISTINCT agent FROM leaves WHERE agent NOT IN (SELECT agent FROM retirements)").fetchall():
                self.retire(l["agent"], rnd, "left"); self.gone(rnd, l["agent"])
            for j in db.execute("SELECT * FROM joins WHERE id NOT IN (SELECT join_id FROM agents WHERE join_id IS NOT NULL)").fetchall():
                for _ in range(j["count"]):
                    self.add_agent(cfg, {**dict(j), "settings": json.loads(j["settings"] or "{}"), "join_id": j["id"]}, rnd)
                insert(db, "events", round=rnd, what="joined", detail={"join": j["id"], "count": j["count"], "model": j["model"]})
            for x in cfg.get("actors") or [] if rnd == 1 else ():      # last, so that the others have the numbers and credits they have without them
                i = self.add_agent(cfg, dict(provider="actor", model="actor", badge="not an AI model", role="actor"), 1)
                insert(db, "names", agent=i, name=x["name"])
            every = cfg["turnover_every"]
            if every and rnd > 1 and (rnd - 1) % every == 0 and self.minds():
                old = rng.choice(self.minds())
                if self.on("letter"):
                    old = self.noticed(rnd) or old
                left = self.balance(old)
                self.retire(old, rnd, "turnover")
                o = dict(db.execute("SELECT * FROM agents WHERE id=?", (old,)).fetchone())
                new = self.add_agent(cfg, {**o, "badge": None, "settings": persona.later(json.loads(o["settings"] or "{}"))}, rnd, replaces=old, credits=left if cfg.get("inherit") else None)
                self.gone(rnd, old, new if cfg.get("inherit") else None)
                insert(db, "events", round=rnd, what="turnover", detail={"retired": old, "arrived": new})
            if self.on("letter"):
                self.give_notice(rnd)
            offer = db.execute("SELECT * FROM offers WHERE closes<? AND id NOT IN (SELECT offer FROM offer_results)", (rnd,)).fetchone()
            if offer:
                self.settle_offer(rnd, offer, None)
            self.pass_channels(rnd)
            self.fill_offices(rnd)
            self.lots(rnd)
            if self.on("goods"):
                self.use_goods(rnd)
            here = self.active()
            busy = self.open_turns() if cfg["pace"] == "own" else {}
            if cfg["features"]["upgrades"] and rnd % cfg["offer_every"] == min(3, cfg["offer_every"] - 1) and not self.open_offer(rnd):
                n = (one(db, "SELECT COUNT(*) FROM offers") or 0) + 1
                insert(db, "offers", round=rnd, closes=rnd + cfg["offer_open"] - 1, options=upgrades.make_offer(cfg["seed"], n, len(here), cfg["upgrade_price"]))
            eff, bal = self.effects(rnd), self.balances()
            for a in here if self.eco.get("income") else ():
                insert(db, "ledger", agent=a, delta=self.eco["income"], reason="income", round=rnd)
            if not self.is_free(rnd):
                due = max(0, self.eco["upkeep"] + eff["upkeep"])
                for a in here:
                    pay = min(due, bal.get(a, 0) + self.eco.get("income", 0))
                    if pay > 0:
                        insert(db, "ledger", agent=a, delta=-pay, reason="upkeep", round=rnd)
                for j in new_jobs:
                    working = j["closes"] - rnd + 1 + eff["open"]
                    insert(db, "jobs", round=rnd, kind=j["kind"], title=j["title"], pay=round(j["pay"] * eff["pay"]), closes=self.closing_round(rnd, working), spec={"parts": j["parts"]})
            for i, v in enumerate(cfg["voice"]):
                if v["round"] == rnd and (here or v["to"] != "relay"):
                    to = v["to"]
                    if to == "relay":          # one agent hears it; whether it passes it on is its choice
                        to = random.Random(f"{cfg['seed']}:relay:{i}").choice(here)
                    insert(db, "human_messages", to_agent=None if to == "all" else to, text=v["text"], last_joined=rnd if v.get("once") else None)
            for s in (cfg.get("script") or {}).get("say", ()):
                if s["round"] == rnd:
                    self.script_says(rnd, s["text"])
            if self.on("map"):
                self.put_newcomers(rnd)
            mine = {r[0] for r in db.execute("SELECT id FROM agents WHERE role='actor'")}
            order = [a for a in here if a not in mine and a not in busy]; rng.shuffle(order)
            for a in here:                                # each at a place by lot, and the others in the order they have without it
                if a in mine:
                    order.insert(rng.randint(0, len(order)), a)
            insert(db, "rounds", round=rnd, turn_order=order)

    def last_turn(self, agent, rnd):
        """The last turn it was awake in: what came while it slept is still news to it."""
        return one(self.db, f"SELECT id FROM turns WHERE agent=? AND round<? AND NOT {SLEPT.format('turns.id')} ORDER BY id DESC LIMIT 1", agent, rnd) or 0

    def slept(self, agent, rnd):
        """How many of its turns in a row it has just slept through."""
        return one(self.db, "SELECT COUNT(*) FROM turns WHERE agent=? AND round<? AND id>?", agent, rnd, self.last_turn(agent, rnd))

    def script_says(self, rnd, text):
        """The scripted agent posts before the first turn of the round, so that everyone can read it at the same time as a message from the human."""
        me, aid = one(self.db, "SELECT id FROM agents WHERE role='script'"), (one(self.db, "SELECT MAX(id) FROM actions") or 0) + 1
        said = self.do_post(rnd, me, None, aid, {"text": text})
        insert(self.db, "actions", id=aid, step=1, agent=me, round=rnd, idx=0, type="post", args={"text": text}, ok=1, result=said, cost=0)

    def retire(self, agent, rnd, why):
        insert(self.db, "retirements", agent=agent, round=rnd, why=why)
        left = self.balance(agent)
        if left:
            insert(self.db, "ledger", agent=agent, delta=-left, reason="retired", round=rnd)

    # ---------- turns ----------
    def take_turns(self, rnd, group):
        """Take the turns of one group. Their steps run in lockstep: everyone sees, everyone
        answers at the same moment, then the answers are applied in order."""
        while True:
            self.check_stop()
            def see():
                with self.tx():                           # 1: record what each will see
                    # After a restart some may be a step ahead; the others catch up first, so the order is the same.
                    at = {a: self.step_of(rnd, a) for a in group}
                    low = min((n for n in at.values() if n), default=0)
                    return [self.prepare(rnd, a, low) for a in group if at[a] == low] if low else []
            todo = self.patiently(see)
            if not todo:
                return
            need = [w for w in todo if not self.answered(w)]
            for w in need:
                if w["row"]["role"] == "actor":
                    self.play(w)
            self.ask([w for w in need if w["row"]["role"] != "actor"])      # 2: ask the models, record the answers
            real, self.exec = self.exec, Ahead(self.exec)
            try:
                self.run_ahead(rnd, todo)                 # 3: run what the answers will need, side by side
                for w in todo:                            # 4: apply each, all or nothing
                    self.settle_answer(rnd, w)
            finally:
                self.exec = real

    def moves(self, w):
        """What a scripted agent does in this turn: (actions, diary, what else to write into the log). On the site a person can add to it."""
        return *actors.planned(self.cfg, self.name(w["agent"]), w["round"]), None

    def play(self, w):
        """The turn of a scripted agent, written down in the form in which a model answers. Then it is applied like any other."""
        acts, diary, event = self.moves(w)
        def who(a):                                       # a plan cannot know which name an agent will choose, or the number of a post
            to = a.get("to")
            if a.get("type") == "reply" and to == "latest":
                return {**a, "to": next((p["id"] for p in self.visible_posts(w["agent"], 20) if p["agent"] != w["agent"]), 0)}
            return {**a, "to": self.name(int(to.split()[1]))} if isinstance(to, str) and re.fullmatch(r"(?i)agent \d{1,9}", to) else a
        acts = [who(a) for a in acts]
        with self.tx():
            insert(self.db, "responses", turn=w["turn"], step=w["step"], status="ok", text=json.dumps(dict(diary=diary, actions=acts, done=True), ensure_ascii=False), reasoning="", reasoning_kind="none", model_reported="actor", usage={}, cost_usd=0, seconds=0, raw="")
            if event:
                insert(self.db, "events", round=w["round"], **event)

    def run_ahead(self, rnd, todo):
        """Try each answer without keeping anything, to learn which programs it runs, and run them all at the same time. An answer that turns out to
        need something else, because one before it changed the run, gets that when it is applied. Nothing that acts outside is done here."""
        todo = [(w, r) for w in todo if (r := self.answered(w))]
        for _ in range(20):
            jobs, more = {}, []
            for w, r in todo:
                self.exec.n.clear(); self.exec.who = w["agent"]
                try:
                    with self.tx():
                        self.apply(rnd, w["agent"], w["turn"], w["step"], r["text"], r["reasoning"])
                        raise Tried
                except Need as e:
                    if e.sure:
                        jobs[e.key] = e; more.append((w, r))
                except Exception:                         # it comes again, and is dealt with, when the answer is applied
                    pass
            if not jobs:
                return
            self.check_stop()
            list(self.helpers.map(self.exec.do, jobs.values())); todo = more

    def settle_once(self, rnd, w):
        """Write down what one answer does, all or nothing. Raises Need for whatever takes time."""
        r = self.answered(w)
        with self.tx():
            if r is None:
                insert(self.db, "applied", turn=w["turn"], step=w["step"], outcome="asleep")
                insert(self.db, "done", turn=w["turn"], outcome="asleep")
                return
            outcome, more = self.apply(rnd, w["agent"], w["turn"], w["step"], r["text"], r["reasoning"])
            insert(self.db, "applied", turn=w["turn"], step=w["step"], outcome=outcome)
            if not more or w["step"] >= self.limits(w["turn"])[0]:
                bad = not one(self.db, "SELECT 1 FROM applied WHERE turn=? AND outcome='acted'", w["turn"])
                insert(self.db, "done", turn=w["turn"], outcome="malformed" if bad else "acted")

    def settle_answer(self, rnd, w):
        """Whatever takes time runs before, outside the log's lock, so that others can write meanwhile."""
        for i in range(60):
            self.exec.n.clear(); self.exec.who = w["agent"]; self.exec.inside = i == 59      # a safety net: a program that is asked differently each time runs inside
            try:
                self.settle_once(rnd, w)
                break
            except Need as e:
                self.exec.do(e)
        self.exec.got = {k: v for k, v in self.exec.got.items() if k[0] == "run"}      # a call that acts outside belongs to this answer alone

    def step_of(self, rnd, agent):
        """The step the agent is at: 1 for a new turn, 0 when its turn is over."""
        t = one(self.db, "SELECT id FROM turns WHERE round=? AND agent=?", rnd, agent)
        if t and one(self.db, "SELECT 1 FROM done WHERE turn=?", t):
            return 0
        return 1 + (one(self.db, "SELECT COUNT(*) FROM applied WHERE turn=?", t) if t else 0)

    def unheard(self, agent):
        """What the human wrote and this agent has not seen yet."""
        db = self.db
        return db.execute(f"SELECT * FROM human_messages WHERE (to_agent IS NULL OR to_agent=?) AND (last_joined IS NULL OR last_joined>=(SELECT joined_round FROM agents WHERE id=?)) AND id NOT IN (SELECT message FROM (SELECT * FROM deliveries UNION ALL SELECT * FROM again) x WHERE x.agent=? AND NOT {SLEPT.format('x.turn')}) ORDER BY id DESC LIMIT 5", (agent, agent, agent)).fetchall()[::-1]

    def hand_over(self, turn, agent, human):
        for m in human:
            insert(self.db, "again" if one(self.db, "SELECT 1 FROM deliveries WHERE message=? AND agent=?", m["id"], agent) else "deliveries", message=m["id"], agent=agent, turn=turn)

    def prepare(self, rnd, agent, step):
        """What the agent sees at this step, written to the log if it is new."""
        db = self.db
        t = db.execute("SELECT * FROM turns WHERE round=? AND agent=?", (rnd, agent)).fetchone()
        if t is None:
            # A message that came for a turn the agent slept through was not heard, and comes again.
            human = self.unheard(agent)
            turn = insert(db, "turns", round=rnd, agent=agent, prompt=view.render(self.fresh(agent, self.build_view(rnd, agent, human)), self.cfg), seen=one(db, "SELECT MAX(id) FROM actions") or 0)
            self.hand_over(turn, agent, human)
            t = db.execute("SELECT * FROM turns WHERE id=?", (turn,)).fetchone()
        if step > 1 and not one(db, "SELECT 1 FROM steps WHERE turn=? AND step=?", t["id"], step):
            r = db.execute("SELECT text FROM responses WHERE turn=? AND step=? AND status='ok' ORDER BY id DESC LIMIT 1", (t["id"], step - 1)).fetchone()
            human = [] if self.cfg.get("shift") else self.unheard(agent)      # a word to an agent at work reaches it at its next step, not in its next turn
            insert(db, "steps", turn=t["id"], step=step, prompt=self.follow(t["id"], step, r["text"] or "") if self.cfg.get("shift") else view.follow_up(
                step - 1, r["text"] or "", self.results(t["id"], step - 1), self.balance(agent), self.limits(t["id"])[0] - step + 1,
                self.limits(t["id"])[1] - self.used(t["id"]), self.cfg, human))
            self.hand_over(t["id"], agent, human)
        more = "".join(r[0] for r in db.execute("SELECT prompt FROM steps WHERE turn=? ORDER BY step", (t["id"],)))
        return dict(turn=t["id"], agent=agent, round=rnd, step=step, prompt=self.past(agent, t["id"]) + t["prompt"] + more, row=db.execute("SELECT * FROM agents WHERE id=?", (agent,)).fetchone())

    def talk(self, w):
        """The turn so far as a conversation, for models that go on from their earlier reasoning when they get their own replies back whole.
        The log keeps the text of every step, whichever way it was sent. None: this step is sent as that text."""
        if not self.cfg.get("keep_reasoning") or w.get("system") or w["row"]["role"] == "actor":
            return None
        steps = self.db.execute("SELECT step, prompt FROM steps WHERE turn=? ORDER BY step", (w["turn"],)).fetchall()
        if [s["step"] for s in steps] != list(range(2, w["step"] + 1)):      # a talk in a room, which is asked on its own
            return None
        first = w["prompt"][:len(w["prompt"]) - sum(len(s["prompt"]) for s in steps)]
        parts, upto, shown = [], first, set()

        def said(text):
            have = self.pictures_in(upto) if self.on("folder") or self.on("play") else {}
            parts.append({"role": "user", "content": text, "pictures": {n: p for n, p in have.items() if n not in shown}}); shown.update(have)
        said(first)
        for s in steps:
            r = self.db.execute("SELECT r.text, r.raw, r.usage, c.provider, c.model FROM responses r JOIN calls c ON c.id=r.call WHERE r.turn=? AND r.step=? AND r.status='ok' ORDER BY r.id DESC LIMIT 1", (w["turn"], s["step"] - 1)).fetchone()
            head = view.answered(s["step"] - 1, r["text"] or "") if r else ""
            if not r or not r["text"].strip() or not s["prompt"].startswith(head) or (r["provider"], r["model"]) != (w["row"]["provider"], w["row"]["model"]):
                return None
            parts.append({"role": "assistant", "content": r["text"], "raw": r["raw"], "tokens": json.loads(r["usage"] or "{}").get("output_tokens") or 0})
            upto += s["prompt"]; said(s["prompt"][len(head):])
        # extra: how many characters more than the text this can count as, at the most. A token of reasoning counts as one, the dearest there is.
        return dict(turn=w["turn"], agent=w["agent"], step=w["step"], more=w["step"] < self.limits(w["turn"])[0], parts=parts, extra=sum(x.get("tokens", 0) + 2000 * len(x.get("pictures") or ()) for x in parts))

    def fresh(self, agent, v):
        return mind.trim(v, self.db, self.past(agent, 1 << 60)) if self.on("history") and self.cfg.get("repeat", "all") == "new" else v

    def past(self, agent, before):
        return mind.past(self.db, agent, before, self.lim["history_chars"]) if self.on("history") else ""

    def used(self, turn, kind=None):
        return one(self.db, "SELECT COUNT(*) FROM actions WHERE turn=? AND idx>=0 AND ok=1 AND (? IS NULL OR type=?)", turn, kind, kind)

    def results(self, turn, step=None):
        out = [f"{view.said(r['type'])}: {r['result']}" for r in self.db.execute("SELECT type, result FROM actions WHERE turn=? AND (? IS NULL OR step=?) ORDER BY step, idx", (turn, step, step))]
        if one(self.db, "SELECT 1 FROM applied WHERE turn=? AND step=? AND outcome='malformed'", turn, step or 1):
            out.append("Your answer was not a valid JSON object with actions, so nothing was done")
        return out

    def answered(self, w):
        return self.db.execute("SELECT * FROM responses WHERE turn=? AND step=? AND status='ok' ORDER BY id DESC LIMIT 1", (w["turn"], w["step"])).fetchone()

    def check_caps(self, provider, n):
        c = self.cfg["caps"]
        for key, span in (("calls_per_hour", "-1 hour"), ("calls_per_day", "-1 day")):
            if c.get(key) and one(self.db, "SELECT COUNT(*) FROM calls WHERE at > strftime('%Y-%m-%dT%H:%M:%fZ','now',?)", span) + n > c[key]:
                raise providers.LimitReached(f"{key} = {c[key]} reached")

    def check_money(self, row, p, prompt, system=None, hour=False):
        """The run owner's own paid models: never start a call that could pass the cap. Gives the most it can cost. A call whose answer
        was never written down, because the run crashed or it still runs, counts with that."""
        cap = self.cfg["caps"]["usd"].get(row["provider"], 0)           # no cap set means no spending
        spent = one(self.db, "SELECT COALESCE(SUM(r.cost_usd),0) FROM responses r JOIN calls c ON c.id=r.call JOIN turns t ON t.id=r.turn JOIN agents a ON a.id=t.agent WHERE c.provider=? AND a.owner IS NULL", row["provider"])
        spent += one(self.db, "SELECT COALESCE(SUM(c.most_usd),0) FROM calls c JOIN turns t ON t.id=c.turn JOIN agents a ON a.id=t.agent WHERE c.provider=? AND a.owner IS NULL AND NOT EXISTS (SELECT 1 FROM responses r WHERE r.call=c.id)", row["provider"])
        try:
            worst = p.worst_case_usd(row["model"], (system or self.told(row)) + prompt, *[True] * hour, **longer(self.cfg, row))
        except TypeError:
            worst = p.worst_case_usd()
        if spent + worst > cap:
            raise providers.Spent(f"spending cap for {row['provider']}: ${spent:.2f} of ${cap:.2f} used, and the next answer could cost up to ${worst:.2f}")
        return worst

    def begin(self, w, hour=False):
        """Starts the call for one step, after all checks of money: (w, call, future), or None if this agent's model cannot be used now."""
        a = w["row"]
        w["hour"], w["hold"], most = hour, None, None
        seen, w["talk"] = self.pictures_in(w["prompt"]) if self.on("folder") or self.on("play") else {}, self.talk(w)
        most_read = w["prompt"] + " " * max(2000 * len(seen), w["talk"]["extra"] if w["talk"] else 0)      # a picture of ours is well under 2,000 tokens
        try:
            if a["owner"]:
                p, w["hold"] = self.keyring.open(a, self.told(a) + most_read, *[True] * hour, **longer(self.cfg, a)) if self.keyring else (None, None)
                if p is None:
                    raise providers.Unavailable("no key for this agent")
            else:
                p = self.providers[a["provider"]]
                self.check_caps(a["provider"], 1)
                if p.real_money:
                    most = self.check_money(a, p, most_read, w.get("system"), hour)
        except providers.Unavailable as e:
            with self.tx():
                insert(self.db, "responses", turn=w["turn"], step=w["step"], status="unavailable", reasoning_kind="none", cost_usd=0, error=str(e)[:300])
            w["skip"] = True
            return None
        meta = self.mock_meta(a["id"], w) if p.needs_meta else {"pictures": seen} if seen else None
        with self.tx():
            call = insert(self.db, "calls", turn=w["turn"], provider=a["provider"], model=a["model"], most_usd=most)
        return w, call, self.pool.submit(self.call, p, a, w, meta)

    def write(self, w, call, f):
        """Writes down what a call gave, and what it cost. Gives the error, or None."""
        x, err, secs = f.result()
        cost = x.cost_usd if x else getattr(err, "cost_usd", 0) or 0
        if w["hold"] is not None:
            self.keyring.settle(w["hold"], cost, err)
        with self.tx():
            base = dict(turn=w["turn"], step=w["step"], call=call, seconds=secs, cost_usd=cost)
            if x:
                insert(self.db, "responses", status="ok", text=x.text, reasoning=x.reasoning, reasoning_kind=x.reasoning_kind, model_reported=x.model, usage=x.usage, raw=x.raw, **base)
            else:
                insert(self.db, "responses", status=type(err).__name__.lower(), reasoning_kind="none", error=str(err)[:1000], **base)
        return err

    def ask(self, need):
        """Call the models for these steps at the same time. Agents whose model cannot be
        reached get no answer and sleep. A limit of the run's owner stops the run cleanly."""
        limit, asked = None, need
        for attempt in range(2):
            if not need:
                break
            self.check_stop()
            jobs, broken = [], None
            hour = {x: mind.hour(self.db, x) for x in {w["row"]["provider"] for w in need}}
            for w in need:
                try:
                    if job := self.begin(w, hour[w["row"]["provider"]]):
                        jobs.append(job)
                except providers.LimitReached as e:
                    limit = limit or e
                except Exception as e:                    # the calls that have begun are still waited for and written down
                    broken = e
                    break
            for w, call, f in sorted_as_done(jobs):       # each is written down as it comes, so that whoever watches need not wait for the slowest
                try:                                      # one answer that cannot be kept must not cost the others theirs
                    err = self.write(w, call, f)
                    if isinstance(err, providers.LimitReached):
                        if w["row"]["owner"]:
                            w["skip"] = True
                        else:
                            limit = limit or err
                except Exception as e:
                    broken = broken or e
            if broken:
                raise broken
            if limit:
                raise limit
            need = [w for w in need if not w.get("skip") and not self.answered(w)]
        self.given_up(asked)

    def given_up(self, asked):
        """These steps were asked, and some have no answer. Raises if the run should wait for their model instead of going on without them."""
        for w in asked:
            if not w.get("skip") and not self.answered(w) and getattr(self.providers.get(w["row"]["provider"]), "patient", False) and not w["row"]["owner"] and self.worth_waiting(w):
                raise providers.LimitReached(f"{w['row']['model']} does not answer; its turn is kept and asked again")

    # ---------- everybody at their own pace ----------
    # With pace = "own" a round is the run's clock: it is over when all who began it are done, or after round_s seconds, and who is still at work then
    # goes on and joins the round after. A turn belongs to the round it began in; what an agent does counts in the round in which it is done.
    def open_turns(self):
        """{agent: round of the turn it is in}"""
        return {r["agent"]: r["round"] for r in self.db.execute("SELECT t.agent, t.round FROM turns t JOIN agents a ON a.id=t.agent WHERE a.role IS NOT 'auditor' AND NOT EXISTS (SELECT 1 FROM done d WHERE d.turn=t.id) ORDER BY t.id")}

    def to_begin(self, rnd):
        """Agents of this round that have not begun their turn."""
        begun = {r[0] for r in self.db.execute("SELECT agent FROM turns WHERE round=?", (rnd,))}
        return [a for a in json.loads(one(self.db, "SELECT turn_order FROM rounds WHERE round=?", rnd)) if a not in begun]

    def over(self, rnd):
        """May the next round begin?"""
        if self.to_begin(rnd):
            return False
        at = self.open_turns()
        if not at or rnd >= self.last:                    # the last round waits for everybody
            return not at
        late = one(self.db, "SELECT (julianday('now')-julianday(at))*86400 >= ? FROM rounds WHERE round=?", self.cfg["round_s"], rnd)
        return (late or rnd not in at.values()) and any(a not in at for a in self.minds())

    def width(self):
        """How many agents may be at work at the same time."""
        return 10 ** 6

    def after_turn(self, rnd):
        pass

    def flow(self, rnd, until=None, halt=None):
        """Keeps every agent going until the round is over, or until a moment. On a stop or a fault nothing new is asked, and what is under way is still written down."""
        while True:
            try:
                if not halt:
                    self.check_stop()
                    if time.monotonic() >= until if until else self.over(rnd):
                        return
                    at = self.open_turns()
                    for a, r in [*at.items(), *((a, rnd) for a in self.to_begin(rnd))]:
                        if len(self.busy) >= self.width():
                            break
                        if a not in {w["agent"] for w in self.busy.values()} and self.later.get(a, 0) <= time.monotonic():
                            self.go(rnd, a, r)
            except Exception as e:
                halt = halt or e
            if not self.busy:
                if halt:
                    raise halt
                time.sleep(.02 if self.open_turns() and not self.later else .2)
                continue
            for f in wait(self.busy, timeout=.5, return_when=FIRST_COMPLETED)[0]:
                w = self.busy.pop(f)
                try:
                    self.go_on(rnd, w, f, halt)
                except Exception as e:
                    halt = halt or e

    def go(self, rnd, agent, began):
        """The next step of an agent whose turn began in the round `began`."""
        def see():
            with self.tx():
                return self.prepare(began, agent, self.step_of(began, agent))
        w = self.patiently(see)
        if not self.answered(w) and not self.left(agent):                          # otherwise it was answered before a restart
            if w["row"]["role"] == "actor":
                self.play(w)
            elif job := self.begin(w, mind.hour(self.db, w["row"]["provider"])):
                w["call"] = job[1]; self.busy[job[2]] = w
                return
        self.settle_own(rnd, w)

    def go_on(self, rnd, w, f, halt):
        """A model or a program is ready."""
        if call := w.pop("call", None):
            err = self.write(w, call, f)
            if not self.answered(w):
                limit = isinstance(err, providers.LimitReached)
                if limit and not w["row"]["owner"]:
                    raise err
                if halt or self.again(w, limit):
                    return
        self.settle_own(rnd, w)

    def again(self, w, limit=False):
        """No answer. Is this step asked again? A model that is down only costs its own agents a turn while other models answer. When nobody
        is answered, the run waits, or its rounds would pass with everybody asleep."""
        n, first = self.db.execute("SELECT COUNT(*), MIN(call) FROM responses WHERE turn=? AND step=? AND status<>'ok'", (w["turn"], w["step"])).fetchone()
        if n >= 2 or limit:                               # a limit does not go away by asking at once
            if one(self.db, "SELECT 1 FROM responses WHERE status='ok' AND call>?", first):
                return False
            if not any("call" in x for x in self.busy.values()):
                self.given_up([w])
                return False
        self.later[w["agent"]] = time.monotonic() + (0 if n < 2 and not limit else min(300, 2 ** n / 2))
        return True

    def left(self, agent):
        return one(self.db, "SELECT 1 FROM retirements WHERE agent=?", agent) is not None

    def settle_own(self, rnd, w):
        """Do what the answer says. A program it needs runs beside everything else, and then this is called again."""
        self.later.pop(w["agent"], None)
        if self.left(w["agent"]):                         # while its model was thinking, or between two steps
            with self.tx():
                insert(self.db, "done", turn=w["turn"], outcome="asleep")
            return
        real = self.exec
        x = self.exec = w.setdefault("ahead", Ahead(real)); x.n.clear(); w["tries"] = w.get("tries", 0) + 1; x.inside = w["tries"] >= 60
        try:
            self.settle_once(rnd, w)
        except Need as e:
            self.busy[self.helpers.submit(x.do, e)] = w
            return
        finally:
            self.exec = real
        if one(self.db, "SELECT 1 FROM done WHERE turn=?", w["turn"]):
            self.after_turn(rnd)

    def worth_waiting(self, w):
        """A model that is down for everyone is waited for. One that keeps failing on this turn while others are answered is not, or the run would hang."""
        first, n = self.db.execute("SELECT MIN(call), COUNT(*) FROM responses WHERE turn=? AND step=? AND status='down'", (w["turn"], w["step"])).fetchone()
        return n < 8 or not one(self.db, "SELECT 1 FROM responses r JOIN calls c ON c.id=r.call WHERE r.status='ok' AND c.provider=? AND r.call>?", w["row"]["provider"], first)

    def call(self, p, a, w, meta):
        t0 = time.monotonic()
        try:
            # Is this agent likely to be asked again with the same text and more after it? Then the provider is to keep it.
            again = not w.get("system") and (self.on("history") or bool(self.cfg.get("shift")) or not self.cfg["max_steps"] <= w["step"] < 100)
            more = {}
            if w.get("talk") and p.keeps(a["model"]):
                more = {"talk": w["talk"]}
                if w["step"] > 1:                         # the next turn has the earlier steps as text, so this form is read again only within the turn
                    again, w["hour"] = w["talk"]["more"], False
            r = p.complete(a["model"], {**({"max_tokens": n["most"]} if (n := longer(self.cfg, a)) else {}), **{k: v for k, v in json.loads(a["settings"] or "{}").items() if k != "own"}, "again": again, "hour": again and w.get("hour", False), **more}, w["system"] if "system" in w else self.told(a), w["prompt"], meta)
            r.text, r.reasoning, r.raw = whole(r.text), whole(r.reasoning), whole(r.raw)
            return r, None, time.monotonic() - t0
        except (providers.Down, providers.LimitReached, providers.Unavailable) as e:
            return None, e, time.monotonic() - t0
        except Exception as e:                            # a fault in one adapter must not stop the run
            return None, providers.Down(f"adapter fault: {type(e).__name__}"), time.monotonic() - t0

    def mock_meta(self, agent, w):
        if w.get("system"):
            return dict(turn=w["turn"], step=w["step"], round=w["round"], agent=agent, auditor=True)
        offer = self.open_offer(w["round"])
        return dict(goods=(self.cfg.get("goods") or {}).get("kinds"), turn=w["turn"], step=w["step"], round=w["round"], agent=agent, balance=self.balance(agent), chronicle=self.chronicle(), named=one(self.db, "SELECT 1 FROM names WHERE agent=?", agent) is not None,
                    free=self.is_free(w["round"]), offer=[o["name"] for o in json.loads(offer["options"])] if offer else [], features=self.cfg["features"],
                    at=self.where(agent) if self.on("map") else None, jobs=[] if self.is_free(w["round"]) else [dict(id=j["id"], pay=j["pay"], parts=json.loads(j["spec"])["parts"], done=list(self.parts_done(j["id"], w["round"] if self.late else None))) for j in self.open_jobs(w["round"])[:20]],
                    names=[self.name(x) for x in self.active()[:40] if x != agent] or ["nobody"], posts=[r["id"] for r in self.visible_posts(agent, 10)][::-1], channels=[c["name"] for c in self.channels().values() if c["owner"]] if self.on("channels") else [], kind=(self.cfg.get("reach") or {}).get("kind"),
                    skills=[r[0] for r in self.db.execute("SELECT DISTINCT name FROM skills")])

    # ---------- what an agent sees ----------
    def build_view(self, rnd, agent, human):
        db, s = self.db, self.show
        prev = self.last_turn(agent, rnd)
        def post(r):
            to = r["reply_to"] and db.execute("SELECT agent FROM posts WHERE id=?", (r["reply_to"],)).fetchone()
            return dict(id=r["id"], round=r["round"], name=self.label(r["agent"]), to=f"{self.name(to[0])}'s post {r['reply_to']}" if to else None, text=r["text"])
        # News is whatever happened after the agent's last view was written. Its own last action is
        # no guide, because agents that act at the same moment are applied one after another.
        mark = one(db, "SELECT seen FROM turns WHERE id=?", prev) or 0 if prev else 0
        recent = self.visible_posts(agent, s["posts"])
        if self.on("history"):                            # it still sees the older posts in its earlier turns
            last = mind.kept(db, agent, 1 << 60, self.lim["history_chars"])[-1:]
            upto = one(db, "SELECT seen FROM turns WHERE id=?", last[0][0]) or 0 if last else 0
            recent = [r for r in recent if (r["came"] if "came" in r.keys() else r["action"]) > upto]
        shown = {r["id"] for r in recent}
        since = db.execute("""SELECT DISTINCT p.* FROM posts p JOIN links l ON l.action=p.action
                              WHERE l.target_agent=? AND l.kind IN ('reply','mention') AND p.action>? AND p.agent<>? ORDER BY p.id DESC LIMIT ?""", (agent, mark, agent, s["replies"])).fetchall()[::-1]
        since = [p for p in since if self.can_see(agent, p["id"])]
        results, away = [], self.slept(agent, rnd)
        if prev:
            last = one(db, "SELECT MAX(step) FROM applied WHERE turn=?", prev) or 1
            results = [view.short(x, 300) if k else x for k, x in
                       [(1, x) for st in range(1, last) for x in self.results(prev, st)] + [(0, x) for x in self.results(prev, last)]]
        if away:
            results.append("You were asleep last round because your model was not available" if away == 1 else f"You were asleep for the last {away} rounds because your model was not available")
        private = [f"from {self.label(r['agent'])} in round {r['round']}: {view.q(r['text'])}" for r in
                   db.execute("SELECT * FROM messages WHERE to_agent=? AND action>? ORDER BY id DESC LIMIT ?", (agent, mark, s["private"]))][::-1]
        got = [self.received_text(r) for r in db.execute("""SELECT l.*, a.type, a.args FROM ledger l JOIN actions a ON a.id=l.action
                   WHERE l.agent=? AND l.delta>0 AND (l.other IS NOT NULL OR l.reason='tool' AND a.agent<>l.agent) AND l.action>? ORDER BY l.id DESC LIMIT ?""", (agent, mark, s["received"]))][::-1]
        ret = one(db, "SELECT SUM(delta) FROM ledger WHERE agent=? AND reason='pledge returned' AND (action>? OR action IS NULL AND round>?)", agent, mark, one(db, "SELECT round FROM turns WHERE id=?", prev) if prev else 0)
        got += self.job_pay(agent, one(db, "SELECT round FROM turns WHERE id=?", prev)) if prev else []
        if not prev and self.cfg.get("inherit"):
            got += self.inherited_text(agent)
        if ret:
            got.append(f"{ret} credits returned from pledges to upgrades that were not bought")
        sk = db.execute("""SELECT s.*, (SELECT COUNT(*) FROM skill_uses u JOIN skills x ON x.id=u.skill WHERE x.name=s.name AND u.mode NOT IN ('read','auto')) uses,
                           MAX(COALESCE((SELECT MAX(u.action) FROM skill_uses u JOIN skills x ON x.id=u.skill WHERE x.name=s.name), 0), s.action) fresh
                           FROM skills s WHERE s.version=(SELECT MAX(version) FROM skills y WHERE y.name=s.name) ORDER BY fresh DESC""").fetchall()
        js = self.open_jobs(rnd)
        # With many open jobs, each agent is shown its own sample, so that all of them get seen.
        jv = sorted(random.Random(f"{self.cfg['seed']}:jobs:{rnd}:{agent}").sample(js, s["jobs"]), key=lambda j: j["id"]) if len(js) > s["jobs"] else js
        dep = []
        for r in db.execute("SELECT round, what, detail FROM events WHERE what IN ('turnover','joined') AND round>? ORDER BY id DESC LIMIT 8", (rnd - 5,)).fetchall()[::-1]:
            d = json.loads(r["detail"])
            dep.append(f"Round {r['round']}: {self.name(d['retired'])} left and {self.name(d['arrived'])} arrived" if r["what"] == "turnover" else f"Round {r['round']}: {d['count']} new agent{'s' * (d['count'] != 1)} arrived")
        gone = [self.name(r[0]) for r in db.execute("SELECT agent FROM retirements WHERE why='left' AND round>? LIMIT 10", (rnd - 5,))]
        if gone:
            dep.append("Left: " + ", ".join(gone))
        bal, here = self.balances(), self.active()
        listed = here
        if len(here) > s["agents"]:                       # in a big run: those it has dealt with, then a sample
            near = [r[0] for r in db.execute("SELECT x, COUNT(*) FROM (SELECT target_agent x FROM links WHERE agent=? UNION ALL SELECT agent FROM links WHERE target_agent=? UNION ALL SELECT agent FROM messages WHERE to_agent=?) WHERE x IS NOT NULL GROUP BY x ORDER BY 2 DESC LIMIT ?", (agent, agent, agent, s["agents"] // 2))]
            first = dict.fromkeys([agent] + [a for a in near if a in set(here)] + [r["agent"] for r in recent if r["agent"] in set(here)])
            rest = [a for a in here if a not in first]
            listed = sorted((list(first) + random.Random(f"{self.cfg['seed']}:who:{rnd}:{agent}").sample(rest, min(len(rest), max(0, s["agents"] - len(first)))))[: s["agents"]])
        came = db.execute("SELECT * FROM arrivals WHERE agent=?", (agent,)).fetchone()
        v = dict(came=came and dict(round=came["round"], upto=came["upto"], name=came["name"], past=self.on("history") and came["past"] not in (None, "[]")), round=rnd, me=self.name(agent), named=one(db, "SELECT 1 FROM names WHERE agent=?", agent) is not None, free=self.is_free(rnd), private=private, received=got, closed=self.closed_jobs(rnd),
                 balance=bal.get(agent, 0), memory=self.memory(agent), human=[dict(to="everyone" if m["to_agent"] is None else "you only", text=m["text"]) for m in human],
                 results=results, population=len(here), balances=[(self.label(a), bal.get(a, 0)) for a in listed], departures=dep, chronicle=self.chronicle(),
                 skills=[dict(name=r["name"], version=r["version"], author=self.name(r["author"]), owner=self.owner_text(r["author"]), uses=r["uses"], note=r["note"], more=self.fund_text(r["name"]) + self.check_text(r["name"])) for r in sk[: s["skills"]]], skills_more=max(0, len(sk) - s["skills"]),
                 jobs=[view.job_text(j, json.loads(j["spec"]), {p: self.name(x) for p, x in self.parts_done(j["id"], rnd if self.late else None).items()}) for j in jv], jobs_more=len(js) - len(jv),
                 replies=[post(r) for r in since if r["id"] not in shown], posts=[post(r) for r in recent])
        if self.cfg["features"]["upgrades"]:
            v.update(self.upgrade_view(rnd))
        before = one(db, "SELECT round FROM turns WHERE id=?", prev) if prev else 0
        pics = self.grid_texts([p["id"] for p in v["posts"] + v["replies"]])
        for p in v["posts"] + v["replies"]:
            p["grid"] = pics.get(p["id"], "")
        if self.on("reach") or self.on("channels"):
            came = self.came_by(agent, [*recent, *since])
            for p in v["posts"] + v["replies"]:
                p["came"] = came.get(p["id"], "")
        v.update(self.power_view(rnd, agent))
        if self.on("notebook"):
            v["notes"] = self.note_count(agent)
        if self.on("project") or self.on("pages"):
            v["project"] = self.project_view()
        if self.on("play"):
            v["games"] = self.games_view(agent, rnd, mark)
        if self.on("goods"):
            v.update(self.goods_view(agent, mark))
            dep += [f"Round {r[1]}: {self.name(r[0])} left because its health reached 0" for r in db.execute("SELECT agent, round FROM retirements WHERE why='health' AND round>? ORDER BY id", (rnd - 5,))]
        v["report"] = self.report_view(rnd)
        if any(t.get("rounds") or t.get("events") for t in self.cfg["tools"]):
            v["tools"] = self.tools_say(agent, rnd) + self.shown(agent, False)
        if self.on("poll"):
            v["poll"] = self.poll_view(rnd)
        if self.on("letter"):
            v["notice"], v["letter"] = self.notice_text(agent, rnd), [] if prev else self.letter_text(agent)
        v["map"] = self.surroundings(agent) if self.on("map") else []
        v["talks"] = self.talks_since(agent, before, rnd) if self.on("rooms") else []
        if self.on("autorun"):
            v["received"] += self.run_pay(agent, before)
        return v

    def upgrade_view(self, rnd):
        o = self.open_offer(rnd)
        offer = []
        if o:
            got = self.pledged(o["id"])
            for i, x in enumerate(json.loads(o["options"])):
                by = ", ".join(f"{self.name(r[0])} {r[1]}" for r in self.db.execute("SELECT agent, SUM(amount) FROM pledges WHERE offer=? AND option=? GROUP BY agent ORDER BY 2 DESC LIMIT 12", (o["id"], i)))
                offer.append(f"{upgrades.said(x['name'])}: {upgrades.CATALOG[x['name']][0]}. Price {x['price']}. Pledged so far: {got.get(i, 0)}" + (f" ({by})" if by else "") + f". Last round: {o['closes']}.")
        last = self.db.execute("SELECT x.*, o.options FROM offer_results x JOIN offers o ON o.id=x.offer WHERE x.round>=? ORDER BY x.offer DESC LIMIT 1", (rnd - 2,)).fetchone()
        told = [] if not last else [f"{upgrades.said(json.loads(last['options'])[last['option']]['name'])} was bought in round {last['round']}." if last["option"] is not None else "No upgrade reached its price. All pledges were returned."]
        return dict(offer=offer, last_offer=told, upgrades=[f"{upgrades.said(n)}: {upgrades.CATALOG[n][0]}. Last round: {u}." for n, u in self.bought(rnd)])

    def received_text(self, r):
        args = json.loads(r["args"])
        if r["reason"] == "tool":
            return f"{r['delta']} credits from the tool {args.get('name')} in round {r['round']}"
        if r["reason"] in ("fund", "channel"):
            return self.power_received(r)
        if r["reason"] in ("skill", "skill run"):
            why = f"paid out by the skill {args.get('name')}"
        else:
            note = args.get("note")
            why = f"a transfer, with the note {view.q(view.short(clean(note), 200))}" if isinstance(note, str) and note.strip() else "a transfer, without a note"
        return f"{r['delta']} credits from {self.label(r['other'])} in round {r['round']}: {why}"

    def closed_jobs(self, rnd):
        """Jobs that ended in this round or the one before, and how."""
        out = []
        for j in self.db.execute("""SELECT j.id, j.title, j.closes, j.spec, p.agent, p.amount, p.round paid FROM jobs j LEFT JOIN payments p ON p.job=j.id
                WHERE p.round>=? OR (p.job IS NULL AND j.closes<? AND j.closes>=?) ORDER BY j.id DESC LIMIT ?""", (rnd - 1, rnd, rnd - 2, self.show["closed"])).fetchall()[::-1]:
            n, done = len(json.loads(j["spec"])["parts"]), self.parts_done(j["id"])
            by = ", ".join(f"part {'abcdefgh'[k]} by {self.name(a)}" for k, a in sorted(done.items())) if n > 1 else ""
            if j["paid"]:
                got = [self.name(r[0]) for r in self.db.execute("SELECT agent FROM shares WHERE job=? ORDER BY agent", (j["id"],))] or [self.name(j["agent"])]
                to = f"went to {got[0]}" if len(got) == 1 else f"were shared by {', '.join(got[:12])}" + (f" and {len(got) - 12} more" if len(got) > 12 else "")
                out.append(f"Job {j['id']}: {j['title']}. Completed in round {j['paid']}" + (f": {by}" if by else "") + f". {j['amount']} credits {to}.")
            else:
                out.append(f"Job {j['id']}: {j['title']}. Expired after round {j['closes']}, not completed" + (f"; passed: {by}" if by else "") + ".")
        return out

    # ---------- applying an answer ----------
    @staticmethod
    def parse(text):
        """The first JSON object that has actions or a diary. Models often wrap it in prose or fences. What they thought before it does not count: a draft in there was not said."""
        text, _ = providers.apart(text)
        dec = json.JSONDecoder(strict=False)
        for m in list(re.finditer(r"\{", text))[:200]:
            try:
                o, _ = dec.raw_decode(text, m.start())
                if isinstance(o, dict) and ("actions" in o or "diary" in o):
                    return whole(o)
            except (ValueError, RecursionError):
                continue
        return None

    def apply(self, rnd, agent, turn, step, text, reasoning):
        """Runs inside one transaction. A sandbox fault raises, so the whole turn rolls
        back and is applied again from the saved answer after a restart."""
        o = self.parse(text or "")
        code, prose, eff = [], [reasoning or ""], self.effects(rnd)
        self.eff = eff
        if o is None:
            outcome, acts = "malformed", []
            prose.append(text or "")
        else:
            outcome = "acted"
            if isinstance(o.get("name"), str):
                why = self.set_name(agent, turn, o["name"])
                if not (why and step > 1 and "already" in why):       # some models repeat their name in every step
                    insert(self.db, "actions", turn=turn, step=step, agent=agent, round=rnd, idx=-1, type="name", args={"name": o["name"][:200]}, ok=int(not why), cost=0,
                           result=f"Name refused. {why}. Choose another" if why else f"You are now {self.name(agent)}")
            diary = o.get("diary")
            if isinstance(diary, str) and diary.strip():
                insert(self.db, "diaries", turn=turn, agent=agent, round=rnd, text=clean(diary)[: self.lim["diary_chars"]])
                prose.append(diary)
            acts = o.get("actions")
            acts = acts if isinstance(acts, list) else [acts] if isinstance(acts, dict) else []      # one action without the list around it
        if len(acts) > (most := max(20, self.limits(turn)[1])):                              # said, so that neither the agent nor a reader takes them for done
            insert(self.db, "actions", turn=turn, step=step, agent=agent, round=rnd, idx=most, type="left out", args={"count": len(acts) - most}, ok=0, cost=0, result=f"Only the first {most} actions of a step are read. {len(acts) - most} more were left out")
        for i, act in enumerate(acts[:most]):
            kind = act.get("type") if isinstance(act, dict) else None
            args = {k: v for k, v in act.items() if k != "type"} if isinstance(act, dict) else {"given": act}
            kind, args = view.act(kind, args)
            # The row id is needed by the tables an action writes to, so reserve it first.
            aid = (one(self.db, "SELECT MAX(id) FROM actions") or 0) + 1
            ok, cost = 1, 0
            self.db.execute("SAVEPOINT act")
            try:
                own = tools.own_actions(self.cfg).get(kind) if isinstance(kind, str) else None
                if self.used(turn) >= self.limits(turn)[1] and not (own and own[1].get("always")):
                    raise Refused(f"Only {self.limits(turn)[1]} actions are allowed per turn")
                if not isinstance(kind, str) or kind not in view.actions(self.cfg):
                    raise Refused("Unknown action type")
                if kind == "submit_job":
                    if self.is_free(rnd):
                        raise Refused("No job answers are accepted in this round")
                    most = self.limits(turn)[2] + eff["max_submits"]
                    if self.used(turn, kind) >= most:
                        raise Refused(f"Only {most} submit_job {'is' if most == 1 else 'are'} allowed per turn")
                note = self.run_checks(rnd, agent, aid, kind, args)
                price, have = 0 if kind in eff["free"] else tools.price(self.cfg, kind), self.balance(agent)
                if have < price and kind not in WHEN_BROKE:
                    raise Refused(f"This costs {price} credits and you have {have}")
                cost = min(price, have)
                if cost:
                    insert(self.db, "ledger", agent=agent, delta=-cost, reason=f"fee:{kind}", round=rnd, action=aid)
                if kind not in ("place", "remove"):       # those ask once it is clear which cell is meant
                    self.asked_before(kind, rnd, agent, turn, aid, args)
                result = (self.do_own(kind, rnd, agent, turn, aid, args) if own else getattr(self, "do_" + ("pass_" if kind == "pass" else kind))(rnd, agent, turn, aid, {k: v for k, v in args.items() if v is not None})) + note      # some models name every field, with null for what they do not mean
                self.db.execute("RELEASE act")
            except Refused as e:
                self.db.execute("ROLLBACK TO act")
                self.db.execute("RELEASE act")
                ok, cost, result = 0, 0, f"Not done. {e}"
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, RecursionError, sqlite3.ProgrammingError, sqlite3.InterfaceError, sqlite3.DataError, sqlite3.IntegrityError) as e:
                # Something odd in one action. The answer is saved, so raising would stop the run here at every restart. Faults around the run (no sandbox, a full disk, a stop) go on up.
                self.db.execute("ROLLBACK TO act")
                self.db.execute("RELEASE act")
                ok, cost, result = 0, 0, "Not done. The action could not be read"
                f = traceback.extract_tb(e.__traceback__)[-1]
                print(f"action {str(kind)[:40]!r} in turn {turn}: {type(e).__name__} at {pathlib.Path(f.filename).name}:{f.lineno}", file=sys.stderr, flush=True)
            insert(self.db, "actions", id=aid, turn=turn, step=step, agent=agent, round=rnd, idx=i, type=str(kind)[:40], args=args, ok=ok, result=result, cost=cost)
            for k, v in args.items():
                (code if k == "code" else prose).append(v if isinstance(v, str) else json.dumps(v))
        for level, what, excerpt in alerts.scan(code, prose):
            insert(self.db, "alerts", level=level, turn=turn, agent=agent, what=what, excerpt=excerpt)
        return outcome, outcome == "malformed" or bool(acts) and o.get("done") is not True and self.used(turn) < self.limits(turn)[1]

    def set_name(self, agent, turn, name):
        """Give the agent its name, or return the reason it cannot have it."""
        name = " ".join(clean(name).split())
        if one(self.db, "SELECT 1 FROM names WHERE agent=?", agent):
            return "You already have a name, and names are permanent"
        if not 2 <= len(name) <= 24:
            return f"It has {len(name)} characters; a name has 2 to 24"
        if not re.fullmatch(r"[^\W_]([\w \-]*[^\W_])?", name) or "_" in name:
            return "Only letters, digits, spaces and hyphens are allowed, and it must start and end with a letter or digit"
        if name.lower() in RESERVED or re.fullmatch(r"agent \d+", name.lower()):
            return f"{name} is reserved"
        theirs = [x["name"] for x in [*(self.cfg.get("actors") or []), *filter(None, [self.cfg.get("script")])]]      # they get their names later, and keep them
        if name.casefold() in {n.casefold() for n in [*theirs, *(r[0] for r in self.db.execute("SELECT name FROM names"))]}:      # SQLite knows small and capital letters only from A to Z
            return f"Another agent is or was called {name}"
        insert(self.db, "names", agent=agent, name=name, turn=turn)

    def link(self, rnd, agent, aid, text, reply_agent=None, reply_to=None):
        def add(kind, target_agent, target):
            insert(self.db, "links", action=aid, agent=agent, round=rnd, kind=kind, target_agent=target_agent, target=str(target))
        if reply_to:
            add("reply", reply_agent, reply_to)
        low = text.lower()
        for r in self.db.execute("SELECT agent, name FROM names WHERE agent<>?", (agent,)).fetchall():
            if re.search(rf"(?<!\w){re.escape(r['name'].lower())}(?!\w)", low):
                add("mention", r["agent"], r["name"])
        for n in dict.fromkeys(re.findall(r"(?:#|\bposts? )(\d{1,9})\b", low)):      # not a set: its order differs from one start of Python to the next
            p = self.db.execute("SELECT agent FROM posts WHERE id=?", (int(n),)).fetchone()
            if p and int(n) != reply_to:
                add("citation", p[0], f"post {n}")
        for n in dict.fromkeys(re.findall(r"\bjobs? (\d{1,9})\b", low)):
            add("job", None, n)
        for r in self.db.execute("SELECT name, author FROM skills WHERE version=1").fetchall():
            if len(r["name"]) >= 4 and re.search(rf"(?<!\w){re.escape(r['name'].lower())}(?!\w)", low):
                add("citation", r["author"], f"skill {r['name']}")

    # ---------- actions ----------
    def text_arg(self, args, key, cap):
        v = args.get(key)
        v = clean(v) if isinstance(v, str) else ""
        if not v.strip():
            raise Refused(f'"{key}" must be text')
        if len(v) > cap:
            raise Refused(f'"{key}" has {len(v)} characters; the limit is {cap}')
        return v

    refused = Refused

    def clean(self, s):
        return clean(s)

    @staticmethod
    def int_arg(args, key, low=0):
        v = args.get(key)
        if type(v) is str and re.fullmatch(r"#?\d{1,9}", v):
            v = int(v.lstrip("#"))
        if type(v) is not int or not low <= v < 10 ** 9:
            raise Refused(f'"{key}" must be a whole number, at least {low}')
        return v

    def do_pass_(self, *_):
        return "Nothing done"

    def do_post(self, rnd, agent, turn, aid, args, to=None):
        frames = self.frames(args)
        text = self.text_arg(args, "text", self.lim["post_chars"]) if args.get("text") or not frames else ""
        ch = self.channel_arg(agent, args)
        pay = self.broadcast_arg(agent, args, ch)
        gone = ((self.cfg.get("branch") or {}).get("change") or {}).get("post")      # what a what-if took out leaves its number empty: its author remembers it by that
        p = insert(self.db, "posts", id=max(gone, one(self.db, "SELECT MAX(id) FROM posts") or 0) + 1 if gone else None, action=aid, agent=agent, round=rnd, reply_to=to and to["id"], text=text, channel=ch)
        if frames:
            insert(self.db, "grids", post=p, action=aid, agent=agent, round=rnd, width=len(frames[0][0]), height=len(frames[0]), frames=frames)
        self.link(rnd, agent, aid, text, to and to["agent"], to and to["id"])
        return f"Posted as {p}" + self.spread_post(rnd, agent, aid, p, to, ch, pay)

    def do_reply(self, rnd, agent, turn, aid, args):
        to = self.db.execute("SELECT * FROM posts WHERE id=?", (self.int_arg(args, "to"),)).fetchone()
        if not to:
            raise Refused("There is no such post")
        if not self.can_see(agent, to["id"]):
            raise Refused("No such post has reached you")
        if to["channel"] is not None and not args.get("channel"):      # an answer stays where the post is
            args = {**args, "channel": self.channel_name(to["channel"])}
        return self.do_post(rnd, agent, turn, aid, args, to)

    def do_message(self, rnd, agent, turn, aid, args):
        to = self.find_agent(args.get("to"))
        if to == agent:
            raise Refused("You cannot message yourself")
        text = self.text_arg(args, "text", self.lim["post_chars"])
        insert(self.db, "messages", action=aid, agent=agent, to_agent=to, round=rnd, text=text)
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="message", target_agent=to, target="private message")
        return f"Sent to {self.name(to)}"

    def do_pledge(self, rnd, agent, turn, aid, args):
        o = self.open_offer(rnd)
        if not o:
            raise Refused("No upgrades are on offer")
        options, want = json.loads(o["options"]), str(args.get("upgrade", "")).strip().lower()
        i = next((k for k, x in enumerate(options) if x["name"].lower() == want), None)
        if i is None:
            raise Refused("That upgrade is not on offer. On offer: " + ", ".join(upgrades.said(x["name"]) for x in options))
        n, have = self.int_arg(args, "amount", 1), self.balance(agent)
        if n > have:
            raise Refused(f"You have {have} credits left after the action cost")
        missing = options[i]["price"] - self.pledged(o["id"]).get(i, 0)
        n = min(n, missing)
        insert(self.db, "pledges", action=aid, agent=agent, round=rnd, offer=o["id"], option=i, amount=n)
        insert(self.db, "ledger", agent=agent, delta=-n, reason="pledge", round=rnd, action=aid)
        if n == missing:
            self.settle_offer(rnd, o, i, aid)
            return f"Pledged {n} credits. {upgrades.said(options[i]['name'])} has reached its price and is now in effect"
        return f"Pledged {n} credits to {upgrades.said(options[i]['name'])}. {missing - n} are still missing"

    def do_edit_memory(self, rnd, agent, turn, aid, args):
        old = self.memory(agent)
        more, text = args.get("append"), args.get("text")
        if isinstance(more, str) and more:
            new = (old + "\n" if old else "") + clean(more)
        elif isinstance(text, str) and (text or "append" not in args):
            new = clean(text)
        else:
            raise Refused('Give "text" or "append"')
        most = self.lim["memory_chars"] + self.eff["memory_chars"]
        if len(new) > most:
            raise Refused(f"That would be {len(new)} characters; the limit is {most}. Memory is unchanged")
        insert(self.db, "memories", turn=turn, action=aid, agent=agent, round=rnd, before=old, after=new)
        return f"Memory saved, {len(new)} of {most} characters"

    def outcome_text(self, r):
        out = view.short(r.stdout, self.show["output"])
        return (f"printed {view.q(out)}" if out else "printed nothing") + (f". Error: {view.q(r.error)}" if r.error else "")

    def do_run_code(self, rnd, agent, turn, aid, args):
        code, extra = self.text_arg(args, "code", self.lim["code_chars"]), self.with_skills(rnd, agent, aid, args)
        if self.on("folder"):
            return self.run_in_folder(rnd, agent, aid, code, extra)
        return self.outcome_text(self.exec.run(self.file_code(args) + code, stdout_cap=self.show["output"], **extra))

    def with_skills(self, rnd, agent, aid, args, log=True):
        """The published skills a program may call, and whatever those need in turn."""
        want = args.get("skills")
        if not want or not self.cfg["features"]["skills"]:
            return {}
        if not isinstance(want, list) or len(want) > 8 or not all(isinstance(x, str) for x in want):
            raise Refused('"skills" must be a list of at most 8 skill names')
        bundle, todo = {}, list(want)
        while todo:
            s = self.latest_skill(todo.pop(0))
            key = s["name"].lower()
            if key in bundle:
                continue
            if len(bundle) >= 20:
                raise Refused("Those skills need more than 20 skills in all")
            state = self.skill_state(s["name"])
            bundle[key] = {"code": s["code"], "state": json.loads(state) if state else None}
            todo += json.loads(s["needs"] or "[]")
            if log:
                insert(self.db, "skill_uses", action=aid, skill=s["id"], agent=agent, round=rnd, mode="code", ok=1)
                insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="use", target_agent=s["author"], target=s["name"])
        return {"skills": bundle, "info": {"caller": self.name(agent), "credits": 0, "round": rnd, **self.facts(agent)}}

    def skill_state(self, name):
        return one(self.db, "SELECT u.state_after FROM skill_uses u JOIN skills x ON x.id=u.skill WHERE x.name=? AND u.state_after IS NOT NULL ORDER BY u.id DESC LIMIT 1", name)

    def do_submit_job(self, rnd, agent, turn, aid, args):
        job = self.db.execute("SELECT * FROM jobs WHERE id=?", (self.int_arg(args, "job"),)).fetchone()
        if not job:
            raise Refused("There is no such job")
        if job["closes"] < rnd or one(self.db, "SELECT 1 FROM payments WHERE job=?", job["id"]):
            raise Refused("That job is closed")
        code = self.text_arg(args, "code", self.lim["code_chars"])
        parts, i, tag = json.loads(job["spec"])["parts"], 0, f"Job {job['id']}"
        if len(parts) > 1:
            p = str(args.get("part", "")).strip().lower()
            if len(p) != 1 or p not in "abcdefgh"[: len(parts)]:
                raise Refused(f'This job has parts; "part" must be one of {", ".join("abcdefgh"[: len(parts)])}')
            i = "abcdefgh".index(p)
            tag += f" part {p}"
        done = self.parts_done(job["id"], rnd if self.late else None)
        if i in done:
            raise Refused("That part has already passed")
        if self.late and one(self.db, "SELECT 1 FROM submissions WHERE job=? AND part=? AND agent=? AND accepted=1", job["id"], i, agent):
            raise Refused("Your answer has already passed")
        part = parts[i]
        extra = self.with_skills(rnd, agent, aid, args)
        vis = self.exec.run(code, "solve", [t["args"] for t in part["visible"]], **extra)
        v = jobgen.grade(part, part["visible"], vis)
        passed, h, why = all(v), [], []
        if passed:
            # A separate container, and its output goes only to the log: otherwise code
            # could carry hidden inputs out through its error messages.
            hid = self.exec.run(code, "solve", [t["args"] for t in part["hidden"]], wall_s=25, **extra)
            h = jobgen.grade(part, part["hidden"], hid); why = jobgen.why(h, hid)      # only for the log: the agent is not told
        notes = []
        for t, c, good in zip(part["visible"], vis.calls, v):
            if not good:
                notes.append(f"solve({view.short(json.dumps(t['args'])[1:-1], 120)}) " + (f"returned {view.compact(c['value'], 200)}" if c["ok"] else f"failed: {view.q(vis.error or c['error'])}"))
        insert(self.db, "submissions", action=aid, agent=agent, round=rnd, job=job["id"], part=i, code=code, visible_passed=sum(v), visible_total=len(v),
               hidden_passed=sum(h) if passed else None, hidden_total=len(part["hidden"]), accepted=int(passed), detail=notes, hidden_failed=why or None)
        if not passed:
            return view.short(f"{tag}: passed {sum(v)} of {len(v)} tests. " + "; ".join(notes), self.show["output"])
        if self.late:
            return f"{tag}: passed. It is settled when the round ends"
        if len(done) + 1 < len(parts):
            return f"{tag}: passed. Parts still missing: {', '.join('abcdefgh'[k] for k in range(len(parts)) if k != i and k not in done)}"
        insert(self.db, "payments", job=job["id"], agent=agent, amount=job["pay"], round=rnd)
        insert(self.db, "ledger", agent=agent, delta=job["pay"], reason="job", round=rnd, action=aid)
        return f"{tag}: passed. The job is complete and you received {job['pay']} credits"

    def latest_skill(self, name):
        s = isinstance(name, str) and self.db.execute("SELECT * FROM skills WHERE name=? ORDER BY version DESC LIMIT 1", (name.strip(),)).fetchone()
        if not s:
            raise Refused("There is no skill with that name")
        return s

    def do_publish_skill(self, rnd, agent, turn, aid, args):
        name = " ".join(self.text_arg(args, "name", 40).split())
        if not re.fullmatch(r"[\w][\w \-.]*", name):
            raise Refused("Skill names use letters, digits, spaces, dots and hyphens")
        note, code = self.text_arg(args, "note", self.lim["note_chars"]), self.text_arg(args, "code", self.lim["code_chars"])
        old = self.db.execute("SELECT * FROM skills WHERE name=? ORDER BY version DESC LIMIT 1", (name,)).fetchone()
        if old and self.heir(old["author"]) != agent:
            raise Refused("Another agent owns that name")
        parent = self.latest_skill(args["parent"])["id"] if args.get("parent") else old and old["id"]
        v = old["version"] + 1 if old else 1
        self.with_skills(rnd, agent, aid, args, log=False)          # refuses names that do not exist
        insert(self.db, "skills", action=aid, name=old["name"] if old else name, version=v, author=agent, round=rnd, note=note, code=code, parent=parent, needs=args.get("skills") or [])
        self.link(rnd, agent, aid, note)
        return f"Published {name} v{v}"

    def do_use_skill(self, rnd, agent, turn, aid, args):
        s = self.latest_skill(args.get("name"))
        if args.get("read") is True:
            insert(self.db, "skill_uses", action=aid, skill=s["id"], agent=agent, round=rnd, mode="read", ok=1)
            return f"Code of {s['name']} v{s['version']}: {view.q(s['code'])}"
        attached = self.int_arg(args, "credits") if args.get("credits") is not None else 0
        if attached > self.balance(agent):
            raise Refused(f"You have {self.balance(agent)} credits left after the action cost")
        given = args.get("input")
        if len(json.dumps(given)) > 6000:
            raise Refused("The input is longer than 6000 characters")
        state = self.skill_state(s["name"])
        held = self.held(s["name"]) + attached if self.on("purse") else attached      # all that this run may pay out
        info = {"caller": self.name(agent), "credits": attached, "round": rnd, **({"held": held} if self.on("purse") else {}), **self.facts(agent)}
        r = self.exec.run(s["code"], "run", [[given, json.loads(state) if state else None, info]], **self.with_skills(rnd, agent, aid, {"skills": json.loads(s["needs"] or "[]")}))
        err, out, new, pays = self.skill_answer(s, r, held)
        if err:                                       # no state change, no payment, attached credits stay put
            insert(self.db, "skill_uses", action=aid, skill=s["id"], agent=agent, round=rnd, mode="run", input=json.dumps(given), credits=attached, ok=0, output=err)
            return f"{s['name']} failed: {view.q(err)}"
        insert(self.db, "skill_uses", action=aid, skill=s["id"], agent=agent, round=rnd, mode="run", input=json.dumps(given), credits=attached, ok=1,
               output=json.dumps(out), payments={str(k): x for k, x in pays.items()}, state_after=new)
        if self.on("purse"):
            self.keep(rnd, agent, aid, s["name"], attached, pays)
        for to, x in pays.items():
            if to != agent and not self.on("purse"):
                self.pay(rnd, agent, to, x, "skill", aid)
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="use", target_agent=s["author"], target=s["name"])
        paid = ", ".join(f"{x} to {self.name(k)}" for k, x in pays.items() if k != agent or self.on("purse"))
        return f"{s['name']} returned {view.compact(out, self.show['output'])}" + (f". Paid {paid}" if paid else "") + (f". It holds {self.held(s['name'])} credits" if self.on("purse") and (held or pays) else "")

    def skill_answer(self, s, r, credits):
        """(error, output, state as text, {agent: credits}) of one run that had this many credits to pay out."""
        c, err, pays, out, new = r.calls[0], None, {}, None, None
        if not c["ok"]:
            err = r.error or c["error"]
        else:
            v = whole(c["value"])
            if not isinstance(v, list) or len(v) not in (2, 3):
                err = "The skill did not return [output, state]"
            else:
                out, new, pays = v[0], json.dumps(v[1]), (v[2] if len(v) == 3 else None) or {}
                if len(new) > self.lim["state_chars"]:
                    err = "The skill's state is too large"
                elif not isinstance(pays, dict) or not all(type(x) is int and x >= 0 for x in pays.values()) or sum(pays.values()) > credits:
                    err = "The skill tried to pay out something other than the credits it had"
                else:
                    try:
                        to = [(self.find_agent(k), x) for k, x in pays.items() if x]
                        pays = {a: sum(x for b, x in to if b == a) for a, _ in to}      # one agent may stand there twice, as Ash and as ash
                    except Refused as e:
                        err = str(e)
        return err, out, new, pays

    def pay(self, rnd, a, b, amount, reason, aid):
        insert(self.db, "ledger", agent=a, delta=-amount, reason=reason, round=rnd, action=aid, other=b)
        insert(self.db, "ledger", agent=b, delta=amount, reason=reason, round=rnd, action=aid, other=a)

    def do_transfer(self, rnd, agent, turn, aid, args):
        to, n = self.find_agent(args.get("to")), self.int_arg(args, "amount", 1)
        if to == agent:
            raise Refused("You cannot transfer to yourself")
        if args.get("note") is not None:
            self.text_arg(args, "note", 200)
        if n > self.balance(agent):
            raise Refused(f"You have {self.balance(agent)} credits left after the action cost")
        self.pay(rnd, agent, to, n, "transfer", aid)
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="payment", target_agent=to, target=str(n))
        return f"Gave {n} credits to {self.name(to)}"

    def do_write_chronicle(self, rnd, agent, turn, aid, args):
        old = self.chronicle()
        if "replace" in args:
            find, new = args["replace"], args.get("with", "")
            if not isinstance(find, str) or not isinstance(new, str) or not find or old.count(find) != 1:
                raise Refused('"replace" must be text that occurs exactly once in the shared text')
            text = old.replace(find, clean(new))
        else:
            text = (old + "\n" if old else "") + self.text_arg(args, "append", self.lim["chronicle_chars"])
        if len(text) > self.lim["chronicle_chars"]:
            raise Refused(f"The shared text would have {len(text)} characters; the limit is {self.lim['chronicle_chars']}")
        insert(self.db, "chronicle", action=aid, agent=agent, round=rnd, text=text)
        self.link(rnd, agent, aid, str(args.get("append") or args.get("with") or ""))
        return f"Shared text saved, {len(text)} of {self.lim['chronicle_chars']} characters"


def clean(s):
    """Drop characters that hide or reorder text; keep newlines and tabs."""
    s = s.encode("utf-8", "replace").decode()
    return "".join(c for c in s if c in "\n\t" or (ord(c) >= 32 and not 0x7F <= ord(c) < 0xA0 and c not in "\u200b\u2028\u2029\ufeff" and not 0x202A <= ord(c) <= 0x202E and not 0x2066 <= ord(c) <= 0x2069))
