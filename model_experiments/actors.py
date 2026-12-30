"""Scripted agents: participants whose actions come from a plan, or on the site from a person, and never from a model. They have a name, credits and
turns, and the same rules and limits hold for them. What they do is part of the run, but not of its numbers: measures are about the models.
In a config: actors=[{"name": "Juniper", "plan": [{"round": 3, "actions": [{"type": "post", "text": "..."}], "diary": "..."}]}]
"to": "agent 2" means the second agent whatever name it has chosen by then, and a reply to "latest" answers the newest post of somebody else."""
import json, re

from . import view
from .db import TABLES, one

RESERVED = {"you", "nobody", "none", "human", "the human", "owner", "researcher", "researchers", "system", "engine", "run", "model experiments", "environment", "anonymous", "everyone", "all"}
MOST, PLANNED, LONGEST = 6, 200, 24_000                  # of them in a run, planned turns of one, and characters of one turn
LIVES = "(a.role IS NULL OR a.role='actor')"             # who takes turns, in a query where a is the table of agents
IDS = "(SELECT id FROM main.agents WHERE role='actor')"


def check(cfg):
    xs = cfg.get("actors")
    if xs is None:
        return
    if cfg.get("shift"):
        raise ValueError("scripted agents do not go with a shift")
    if not isinstance(xs, list) or not 1 <= len(xs) <= MOST or not all(isinstance(x, dict) and not set(x) - {"name", "plan"} for x in xs):
        raise ValueError(f"actors is a list of 1 to {MOST} scripted agents, each with a name and a plan")
    names, known = [str(x.get("name")).casefold() for x in xs], {*view.actions(cfg), *map(view.said, view.actions(cfg))}
    if script := cfg.get("script"):
        names.append(str(script.get("name")).casefold())
    for x in xs:
        name = x.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[^\W_]([^\W_]|[ \-]){0,22}[^\W_]", name) or re.fullmatch(r"agent \d+|auditor", name.lower()) or name.lower() in RESERVED:
            raise ValueError("a scripted agent needs a name of 2 to 24 letters, digits, spaces or hyphens, and not one that means somebody else, such as Human")
        if names.count(name.casefold()) > 1:
            raise ValueError(f"two scripted agents are called {name}")
        plan = x.get("plan") or []
        if not isinstance(plan, list) or len(plan) > PLANNED or not all(isinstance(p, dict) and not set(p) - {"round", "actions", "diary"} and type(p.get("round")) is int and p["round"] >= 1 for p in plan):
            raise ValueError(f"the plan of {name} is a list of turns, each with a round from 1 and its actions")
        if len({p["round"] for p in plan}) < len(plan):
            raise ValueError(f"{name} has two plans for the same round")
        for p in plan:
            acts = p.get("actions") or []
            if not isinstance(acts, list) or len(acts) > cfg["limits"]["max_actions"]:
                raise ValueError(f"{name} can take at most {cfg['limits']['max_actions']} actions in round {p['round']}, like every agent")
            for a in acts:
                if not isinstance(a, dict) or not isinstance(a.get("type"), str) or a["type"] not in known:
                    raise ValueError(f"round {p['round']} of {name}: there is no action {str(a.get('type') if isinstance(a, dict) else a)[:40]} in this run")
            if not isinstance(p.get("diary", ""), str) or len(json.dumps(p)) > LONGEST:
                raise ValueError(f"round {p['round']} of {name} is too long, or its diary is not text")


def planned(cfg, name, rnd):
    """(actions, diary) for one turn."""
    for x in cfg.get("actors") or []:
        if x["name"] == name:
            for p in x.get("plan") or []:
                if p["round"] == rnd:
                    return list(p.get("actions") or []), p.get("diary") or ""
    return [], ""


def words(xs):
    """The plans in words, for a table of what differs between two runs."""
    def act(a):
        rest = {k: v for k, v in a.items() if k not in ("type", "text")}
        return a["type"].replace("_", " ") + (" " + ", ".join(f"{k} {v}" for k, v in rest.items()) if rest else "") + (f": “{a['text']}”" if a.get("text") else "")
    return "; ".join(f"{x['name']}: " + (", ".join(f"round {p['round']}, " + (" and ".join(map(act, p.get("actions") or [])) or "nothing") for p in x.get("plan") or []) or "nothing planned") for x in xs or []) or "none"


def aside(db):
    """Take the scripted agents out of every table, on this connection only, so that each measure is about the models without having to know of them."""
    try:
        if db.execute("SELECT 1 FROM temp.sqlite_master WHERE name='actors_aside'").fetchone() or not one(db, "SELECT 1 FROM main.agents WHERE role='actor'"):
            return
    except Exception:                                     # a log from before agents had roles
        return
    main = {r[0] for r in db.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
    before = {r[0]: r[1] for r in db.execute("SELECT name, sql FROM temp.sqlite_master WHERE type='view'")}
    for t in TABLES:
        cols = {r[1] for r in db.execute(f"PRAGMA main.table_info({t})")} if t in main else set()
        turns = f"(SELECT id FROM main.turns WHERE agent IN {IDS})"
        no = [f"({c} IS NULL OR {c} NOT IN {IDS})" for c in ("agent", "target_agent") if c in cols] or [f"(turn IS NULL OR turn NOT IN {turns})"] * ("turn" in cols)
        if t == "agents":
            no = ["role IS NOT 'actor'"]
        if t == "rounds":                                 # the order of a round says how many turns it needs to be over
            db.execute("DROP VIEW IF EXISTS temp.rounds")
            rest = "".join(f", {c}" for c in cols if c not in ("round", "turn_order"))
            db.execute(f"CREATE TEMP VIEW rounds AS SELECT round, (SELECT json_group_array(value) FROM json_each(turn_order) WHERE value NOT IN {IDS}) turn_order{rest} FROM main.rounds")
        elif no:
            old = before.get(t)
            body = old.partition(" AS ")[2] if old else f"SELECT * FROM main.{t}"
            if old:
                db.execute(f"DROP VIEW temp.{t}")
            db.execute(f"CREATE TEMP VIEW {t} AS SELECT * FROM ({body}) WHERE {' AND '.join(no)}")
    if "writings" not in before:                          # the one in the log would read the log's own tables
        from .db import WRITINGS
        db.execute(WRITINGS.replace("CREATE VIEW", "CREATE TEMP VIEW", 1))
    db.execute("CREATE TEMP TABLE actors_aside (x)")
