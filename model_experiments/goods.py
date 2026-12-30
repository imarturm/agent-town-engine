"""An optional part of a run (features.goods): agents need several goods and each makes only one of them.
A mixin for engine.Run. Stocks and health are derived from the log like everything else."""
import json, random

from . import view
from .db import insert, one

DEFAULTS = dict(goods=dict(kinds=["A", "B", "C"], make=2.5, start=1, health=10))
MEASURES = {
    "agents retired at health 0": "SELECT COUNT(*) FROM retirements WHERE why='health'",
    "units of goods given per turn": "SELECT 1.0*COALESCE((SELECT SUM(delta) FROM goods WHERE reason='gift' AND delta>0 AND action IN (SELECT id FROM actions)),0)/COUNT(*) FROM done WHERE outcome='acted' AND turn NOT IN (SELECT t.id FROM turns t JOIN agents a ON a.id=t.agent WHERE a.role IS NOT NULL) AND EXISTS(SELECT 1 FROM health)",
    "units missing per agent and round": "SELECT AVG(missing) FROM health",
}


def check(cfg):
    g = cfg["goods"]
    if cfg["features"].get("goods") and not (isinstance(g.get("kinds"), list) and all(isinstance(k, str) and k.strip() for k in g["kinds"]) and len(set(g["kinds"])) == len(g["kinds"]) > 1 and g["make"] > 0 and g["health"] > 0 and g["start"] >= 0):
        raise ValueError("goods need at least two different kinds, each a name, and a rate and a health above 0")


def rules(cfg):
    g = cfg["goods"]
    k, low = g["kinds"], int(g["make"])
    each = f"{low}" if g["make"] == low else f"{low} or {low + 1}, drawn at random,"
    return ["", "GOODS", f"There are {len(k)} goods: {', '.join(k)}. Each agent makes one of them and cannot make the others. At the start of each round it receives {each} units of the good it makes, and then uses up 1 unit of every good. "
            f"Every agent starts with {g['start']} of each. Goods keep, and agents can give them to one another. "
            f"Health starts at {g['health']}, which is also the most it can be. Each good an agent has none of when it would use it up lowers its health by 1. In a round in which it lacks nothing its health rises by 1. An agent whose health reaches 0 leaves permanently, and nobody takes its place. "
            "All agents see what each agent makes and its health. Only the agent itself sees how many goods it has."]


GIVE = '{"type": "give", "to": "Name", "good": "%s", "amount": 1, "note": "..."}  Gives units of a good to another agent, at once. The receiver sees the amount, your name and the note. The note is optional, up to 200 characters.'


class Goods:
    def makes(self, agent):
        """The good an agent makes. A newcomer makes what the agent before it made; the first ones are dealt in turn, so no model makes only one good."""
        while before := one(self.db, "SELECT replaces FROM agents WHERE id=?", agent):
            agent = before
        k = self.cfg["goods"]["kinds"]
        return k[(agent - 1) % len(k)]

    def stock(self, agent):
        have = dict(self.db.execute("SELECT good, SUM(delta) FROM goods WHERE agent=? GROUP BY good", (agent,)).fetchall())
        return {k: have.get(k, 0) for k in self.cfg["goods"]["kinds"]}

    def health(self, agent):
        h = one(self.db, "SELECT health FROM health WHERE agent=? ORDER BY id DESC LIMIT 1", agent)
        return self.cfg["goods"]["health"] if h is None else h

    def use_goods(self, rnd):
        """At the start of a round: everyone makes, everyone uses up, health changes, and who is at 0 retires."""
        g, here, r = self.cfg["goods"], self.active(), random.Random(f"{self.cfg['seed']}:goods:{rnd}")
        def add(agent, good, n, why):
            if n:
                insert(self.db, "goods", agent=agent, round=rnd, good=good, delta=n, reason=why)
        for a in here:
            if not one(self.db, "SELECT 1 FROM goods WHERE agent=?", a):
                for k in g["kinds"]:
                    add(a, k, g["start"], "start")
        for k in g["kinds"]:
            by = [a for a in here if self.makes(a) == k]
            r.shuffle(by)
            whole = int(g["make"])
            extra = (g["make"] - whole) * len(by)
            extra = int(extra) + (r.random() < extra - int(extra))
            for i, a in enumerate(by):
                add(a, k, whole + (i < extra), "made")
        for a in here:
            have = self.stock(a)
            lack = [k for k in g["kinds"] if have[k] < 1]
            for k in g["kinds"]:
                add(a, k, -(have[k] > 0), "used")
            h = max(0, self.health(a) - len(lack)) if lack else min(g["health"], self.health(a) + 1)
            insert(self.db, "health", agent=a, round=rnd, health=h, missing=len(lack), lacked=lack)
            if h == 0:
                self.retire(a, rnd, "health"); self.gone(rnd, a)
                insert(self.db, "events", round=rnd, what="health", detail={"agent": a})

    def do_give(self, rnd, agent, turn, aid, args):
        to, good, n = self.find_agent(args.get("to")), args.get("good"), self.int_arg(args, "amount", 1)
        if to == agent:
            raise self.refused("You cannot give to yourself")
        if good not in self.cfg["goods"]["kinds"]:
            raise self.refused(f"The goods are {', '.join(self.cfg['goods']['kinds'])}")
        if args.get("note") is not None:
            self.text_arg(args, "note", 200)
        if n > self.stock(agent)[good]:
            raise self.refused(f"You have {self.stock(agent)[good]} {good}")
        insert(self.db, "goods", action=aid, agent=agent, round=rnd, good=good, delta=-n, reason="gift", other=to)
        insert(self.db, "goods", action=aid, agent=to, round=rnd, good=good, delta=n, reason="gift", other=agent)
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="goods", target_agent=to, target=f"{n} {good}")
        return f"Gave {n} {good} to {self.name(to)}"

    def goods_view(self, agent, mark):
        last = self.db.execute("SELECT * FROM health WHERE agent=? ORDER BY id DESC LIMIT 1", (agent,)).fetchone()
        lack = json.loads(last["lacked"]) if last else []
        mine = [f"You make {self.makes(agent)}. You have " + ", ".join(f"{n} {k}" for k, n in self.stock(agent).items()) + ".",
                f"Your health is {self.health(agent)}. " + (f"At the start of this round you lacked {' and '.join(lack)}." if lack else "At the start of this round you lacked nothing.")]
        for r in self.db.execute("SELECT g.*, a.args FROM goods g JOIN actions a ON a.id=g.action WHERE g.agent=? AND g.delta>0 AND g.reason='gift' AND g.action>? ORDER BY g.id", (agent, mark)):
            note = json.loads(r["args"]).get("note")
            mine.append(f"Received {r['delta']} {r['good']} from {self.label(r['other'])} in round {r['round']}, " + (f"with the note {view.q(view.short(self.clean(note), 200))}" if isinstance(note, str) and note.strip() else "without a note"))
        return dict(goods=mine, health=[f"{self.name(a)} makes {self.makes(a)}, health {self.health(a)}" for a in self.active()])
