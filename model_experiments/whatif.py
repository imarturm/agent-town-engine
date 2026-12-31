"""What if: go back to the start of a round of a run, change one thing, and run it on from there several times, beside branches
in which nothing was changed. Both sides share one past, word for word: it is a copy of the log up to that round. Without the unchanged
branches a result would mean nothing, because no two futures are the same. Everything is made stopped; nothing here calls a model."""
import json, os, pathlib, shutil, sqlite3, tempfile

from . import actors, engine, models, tools
from .db import TABLES, connect, create, fit, one, config_of, outdated

PAUSED = "a branch, waiting to be started"
PLAN = "claude-plan"
SIDES = ("as-it-was", "changed")
CAN = {PLAN, "anthropic", "mock", *models.CATALOG}      # what this computer can run by itself
# What a run did after the split. Measures of a branch count only this; stocks, such as credits and files, stay whole.
FLOWS = ("posts", "messages", "actions", "turns", "diaries", "links", "submissions", "jobs", "payments", "skill_uses", "skills", "chronicle", "blocks", "grids", "pictures", "sounds", "films", "room_lines", "no_solutions", "notes", "writings")


def cut(db, rnd):
    """Take everything from the start of round rnd on out of a copy of a log. The engine derives all state from the log, so the run then stands where it stood."""
    start = one(db, "SELECT at FROM rounds WHERE round=?", rnd)
    if not start and rnd > 1 and one(db, "SELECT MAX(round) FROM rounds") == rnd - 1:       # it goes on from its end, so nothing is taken out
        for (t,) in db.execute("SELECT name FROM main.sqlite_master WHERE type='trigger'").fetchall():
            db.execute(f'DROP TRIGGER "{t}"')
        return
    if not start or rnd < 2:
        raise ValueError(f"round {rnd} isn't one this run can be taken back to")
    before = one(db, "SELECT MAX(d.at) FROM done d JOIN turns t ON t.id=d.turn WHERE t.round<?", rnd) or start
    said = {v["text"] for v in json.loads(one(db, "SELECT value FROM meta WHERE key='config'")).get("voice") or [] if v["round"] >= rnd}
    db.execute("CREATE TEMP TABLE later AS SELECT id FROM turns WHERE round>=?", (rnd,))
    have = {r[0] for r in db.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
    for (t,) in db.execute("SELECT name FROM main.sqlite_master WHERE type='trigger'").fetchall():
        db.execute(f'DROP TRIGGER "{t}"')
    # Messages of the human that were waiting when the round began were there already. Those of the config are sent again by the engine.
    for m in db.execute("SELECT id, text FROM human_messages WHERE at>=?", (before,)).fetchall():
        if m["text"] in said or one(db, "SELECT at FROM human_messages WHERE id=?", m["id"]) > start:
            db.execute("DELETE FROM human_messages WHERE id=?", (m["id"],))
    for t in TABLES:
        if t not in have or t in ("meta", "rounds", "turns", "human_messages"):
            continue
        cols = {r[1] for r in db.execute(f"PRAGMA table_info({t})")}
        if t in ("moments", "labels"):                  # what readers said later
            db.execute(f"DELETE FROM {t}")
        elif t in ("joins", "leaves"):                  # asked for before the round began, acted on when it does
            db.execute(f"DELETE FROM {t} WHERE at>?", (start,))
        elif t == "agents":
            db.execute("DELETE FROM agents WHERE joined_round>=?", (rnd,))
        elif "round" in cols:
            db.execute(f"DELETE FROM {t} WHERE round>=? OR round IS NULL AND at>=?", (rnd, before))
        elif "turn" in cols:
            db.execute(f"DELETE FROM {t} WHERE turn IN (SELECT id FROM temp.later)")
        else:
            db.execute(f"DELETE FROM {t} WHERE at>=?", (before,))
    db.execute("DELETE FROM turns WHERE round>=?", (rnd,))
    db.execute("DELETE FROM rounds WHERE round>=?", (rnd,))
    db.execute("DELETE FROM names WHERE agent NOT IN (SELECT id FROM agents)")      # one that came later with a name from another run
    db.execute("DROP TABLE temp.later")


def after(db):
    """What the numbers of a run are about: its models, and in a branch only what they did after the split. On this connection only."""
    since(db); actors.aside(db)


def since(db):
    """For a branch: its measures see only what was done after the split. On this connection only."""
    x = json.loads(one(db, "SELECT value FROM meta WHERE key='config'") or "{}").get("branch")
    if not x or x.get("more") or db.execute("SELECT 1 FROM temp.sqlite_master WHERE name='after_split'").fetchone():
        return
    here = {r[0] for r in db.execute("SELECT name FROM main.sqlite_master")}
    for t in FLOWS:
        if t in here and not db.execute("SELECT 1 FROM temp.sqlite_master WHERE name=?", (t,)).fetchone():      # a view made on this connection reads the ones below
            db.execute(f"CREATE TEMP VIEW {t} AS SELECT * FROM main.{t} WHERE round>={int(x['round'])}")
    db.execute("CREATE TEMP VIEW done AS SELECT * FROM main.done WHERE turn IN (SELECT id FROM main.turns WHERE round>=%d)" % int(x["round"]))
    db.execute("CREATE TEMP TABLE after_split (x)")


def told(db, change):
    """(round, what the change is in words, how many had met it already). Raises ValueError where it cannot be made."""
    if change.get("more"):
        if tools.over(db, json.loads(one(db, "SELECT value FROM meta WHERE key='config'"))):
            raise ValueError("a tool from its maker ended this run, so it can't continue")
        return (one(db, "SELECT MAX(round) FROM rounds") or 0) + 1, "", 0
    if change.get("post") is not None:
        p = db.execute("SELECT p.*, n.name FROM posts p LEFT JOIN names n ON n.agent=p.agent WHERE p.id=?", (change["post"],)).fetchone()
        if not p:
            raise ValueError("there is no such post")
        if one(db, "SELECT 1 FROM posts WHERE reply_to=? AND round=?", p["id"], p["round"]) or one(db, "SELECT 1 FROM links WHERE kind='repost' AND target=? AND round=?", str(p["id"]), p["round"]):
            raise ValueError("somebody answered this post or passed it on in the same round, so it can't be taken out cleanly. Try a message to everyone instead")
        if "steps_seen" in {r[0] for r in db.execute("SELECT name FROM sqlite_master")}:
            met = one(db, "SELECT COUNT(DISTINCT t.agent) FROM turns t LEFT JOIN steps_seen s ON s.turn=t.id WHERE t.round=?1 AND t.agent<>?2 AND (t.seen>=?3 OR s.seen>=?3)", p["round"], p["agent"], p["action"])      # seen counts actions, not posts
        else:
            met = one(db, "SELECT COUNT(*) FROM turns WHERE round=? AND agent<>? AND seen>=?", p["round"], p["agent"], p["action"])
        return p["round"] + 1, f"post {p['id']} by {p['name'] or 'agent ' + str(p['agent'])} had never been there", met
    text, rnd = change.get("message"), change.get("round")
    if not isinstance(text, str) or not text.strip() or len(text) > 2000 or type(rnd) is not int or rnd < 2:
        raise ValueError("say what to change: a post, or a message of up to 2000 characters and a round from 2 on")
    return rnd, f"everyone had got this message from the human in round {rnd}: “{text.strip()}”", 0


def used(db, rnd, here, guess):
    """{model: (turns, the tokens of every call in them)}: what the last five rounds before the split really used. Most of it is what agents read again of their own past."""
    out = {}
    for m in {a["model"] for a in here}:
        us = [u for r in db.execute("SELECT r.usage FROM responses r JOIN turns t ON t.id=r.turn JOIN agents a ON a.id=t.agent WHERE a.model=? AND a.role IS NULL AND t.round BETWEEN ? AND ? AND r.status='ok' AND json_valid(r.usage)", (m, rnd - 5, rnd - 1)) if isinstance(u := json.loads(r[0]), dict) and u.get("output_tokens")]
        turns = one(db, "SELECT COUNT(*) FROM turns t JOIN agents a ON a.id=t.agent WHERE a.model=? AND a.role IS NULL AND t.round BETWEEN ? AND ?", m, rnd - 5, rnd - 1)
        out[m] = (turns, us) if us else guess
    return out


def price(plan, crowd):
    """What one future should cost. crowd: (company, model) of each agent. Each agent's past is written anew once, because no company has kept it for a new run."""
    def agent(c, m):
        turns, us = plan["use"][m]; past = sum(u.get("cache_read_input_tokens") or 0 for u in us) / len(us)
        return plan["rounds"] * sum(models.cost(c, m, u) for u in us) / turns + models.cost(c, m, dict(cache_creation_input_tokens=past)) - models.cost(c, m, dict(cache_read_input_tokens=past))
    each = {x: agent(*x) for x in set(crowd)}
    return sum(each[x] for x in crowd)


def look(name, change, rounds=5):
    """What a branch would be: {round, says, met, agents, old, trunk}, and what an agent's turns there would read and write. Changes nothing."""
    if type(rounds) is not int or not 1 <= rounds <= 60:
        raise ValueError("continue for 1 to 60 rounds")
    db = connect(engine.run_dir(name) / "run.db", readonly=True); fit(db)      # older logs lack some columns
    try:
        old = config_of(one(db, "SELECT value FROM meta WHERE key='config'"))
        if old.get("shift") or old.get("branch") or any(t.get("host") for t in old.get("tools") or []):
            raise ValueError("this kind of run can't be continued from a round")
        if why := outdated(db):
            raise ValueError(why)
        if one(db, "SELECT 1 FROM agents WHERE unverified=1 OR provider NOT IN (%s) LIMIT 1" % ",".join("?" * (len(CAN) + 1)), *CAN, "script"):
            raise ValueError("a plan, a person or somebody's own computer answers for an agent here, so what comes next can't be run again")
        rnd, says, met = told(db, change)
        if not change.get("more") and not one(db, "SELECT 1 FROM rounds WHERE round=?", rnd):
            raise ValueError(f"the change would show from round {rnd} on, but the run never got to round {rnd}. Choose an earlier {'post' if change.get('post') is not None else 'round'}")
        if old.get("pace") == "own" and one(db, "SELECT 1 FROM turns t JOIN rounds r ON r.round=? LEFT JOIN done d ON d.turn=t.id WHERE t.round<r.round AND (d.at IS NULL OR d.at>r.at)", rnd):
            raise ValueError(f"an agent was in the middle of its turn when round {rnd} began, so the run can't be cut there. Choose another round")
        here = [dict(r) for r in db.execute("SELECT * FROM agents WHERE role IS NULL AND joined_round<=? AND id NOT IN (SELECT agent FROM retirements WHERE round<?)", (rnd, rnd))]
        steps = max(1, (one(db, "SELECT COUNT(*) FROM applied") or 0) / max(1, one(db, "SELECT COUNT(*) FROM turns")))
        read = (one(db, "SELECT AVG(LENGTH(prompt)) FROM (SELECT prompt FROM turns WHERE round<=? ORDER BY id DESC LIMIT 200)", rnd) or 0) + len(one(db, "SELECT value FROM meta WHERE key='system_prompt'") or "")
        out = [x for x in (json.loads(r[0]).get("output_tokens") for r in db.execute("SELECT usage FROM responses WHERE status='ok' AND json_valid(usage) ORDER BY id DESC LIMIT 300")) if x]
        use = used(db, rnd, here, (1, [dict(input_tokens=int(read / 4), output_tokens=int(sum(out) / len(out) if out else 2000))] * max(1, round(steps))))
    finally:
        db.close()
    return dict(round=rnd, says=says, met=met, agents=here, old=old, rounds=rounds, last=rnd - 1 + rounds, calls=round(rounds * sum(len(use[a["model"]][1]) / use[a["model"]][0] for a in here)), use=use)


def config(name, plan, change, changed):
    """The settings of a branch: those of the run, and what was changed where it split off. The rest stays the same, jobs included."""
    old, c = plan["old"], {k: v for k, v in change.items() if v is not None}
    voice = [*(old.get("voice") or []), dict(round=plan["round"], to="all", text=change["message"].strip())] if changed and change.get("message") else old.get("voice")
    return {**{k: v for k, v in old.items() if k not in ("experiment", "agents", "voice")}, "agents": [], "max_rounds": plan["last"], "branch": dict(run=name, round=plan["round"], change=c if changed else None), **({"voice": voice} if voice else {})}


def split(name, plan, change, runs, pays, most=None):
    """Put the past of a run into new, empty ones that are stopped. runs: their names. pays(agent): (provider, owner, key_ref) of whoever runs it from here on."""
    fd, trunk = tempfile.mkstemp(prefix="model-experiments-", suffix=".db", dir=engine.DATA); os.close(fd); trunk = pathlib.Path(trunk)
    try:
        a, b = connect(engine.run_dir(name) / "run.db", readonly=True), sqlite3.connect(trunk, isolation_level=None)
        a.backup(b); a.close(); b.row_factory = sqlite3.Row
        b.execute("PRAGMA journal_mode=DELETE"); create(b); cut(b, plan["round"])
        b.execute("UPDATE agents SET owner=NULL, key_ref=NULL"); b.execute("DELETE FROM joins"); b.execute("DELETE FROM leaves")      # who ran them before is nobody's business here
        for x in plan["agents"]:
            b.execute("UPDATE agents SET provider=?, owner=?, key_ref=? WHERE id=?", (*pays(x), x["id"]))
        b.execute("VACUUM"); b.close()
        if most and trunk.stat().st_size * len(runs) > most:
            raise ValueError("the log of this run is too long for that many copies. Choose fewer")
        for n in runs:
            to = engine.run_dir(n) / "run.db"
            d = connect(to, readonly=True); cfg = one(d, "SELECT value FROM meta WHERE key='config'"); d.close()
            for f in (to, to.with_name("run.db-wal"), to.with_name("run.db-shm")):
                f.unlink(missing_ok=True)
            shutil.copyfile(trunk, to)
            d = sqlite3.connect(to, isolation_level=None)
            if json.loads(cfg)["branch"]["change"] and change.get("post") is not None:
                act = d.execute("SELECT action FROM posts WHERE id=?", (change["post"],)).fetchone()[0]
                d.execute("DELETE FROM links WHERE action=?", (act,))
                for t in ("grids", "reached"):
                    d.execute(f"DELETE FROM {t} WHERE post=?", (change["post"],))
                d.execute("DELETE FROM posts WHERE id=?", (change["post"],))
            d.execute("UPDATE meta SET value=? WHERE key='config'", (cfg,))
            d.row_factory = sqlite3.Row; create(d); d.close()
    finally:
        for f in engine.DATA.glob(trunk.name + "*"):
            f.unlink()
