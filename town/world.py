"""Optional parts of a town, each a config switch: map, land, rooms, autorun, grids and steps under
"features", and the starting conditions "start" and "inherit".
A mixin for engine.Town. As everywhere, all state is derived from the log."""
import json, math, random, statistics
from collections import deque

from . import plain, view
from .db import insert, one
from .view import COLORS

NAMES = {v: k for k, v in COLORS.items()}
DEFAULTS = dict(
    map=dict(width=24, height=16, sight=4, reach=2, steps=60, start="together"),
    places=dict(yard_share=.25),
    rooms=dict(turns=3, size=6, chars=400),
    autorun=dict(fee=2, most=40),
    grids=dict(side=16, frames=8, shown=1200),
    steps=dict(most=4, actions=2, submits=1),        # an extra step also raises these two limits of the turn
    land=dict(most=40),
    signs=dict(chars=80, shown=40),
    fade=dict(rounds=6),
    letter=dict(chars=2000, notice=3),               # rounds between the notice and the retirement
    start=None, inherit=False, spread=1.0,
)
STARTS = (None, "equal", "random", "unexplained")
NEW = ("map", "places", "rooms", "autorun", "grids", "steps", "land", "signs", "facts", "letter", "purse", "fade")
ROOM = 100          # the quick turns of a talk are logged as steps 101, 102, ... of the agent's turn


class Refused(Exception):
    """The action is not possible. The agent is told why and pays nothing."""


def near(a, b, reach):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= reach


def amounts(n, mean, spread, low=1):
    """n unequal amounts with this mean: evenly spaced points of a lognormal curve, richest first."""
    raw = [math.exp(spread * statistics.NormalDist().inv_cdf((i + .5) / n)) for i in range(n)][::-1]
    out = [max(low, round(x * n * mean / sum(raw))) for x in raw]
    if out:                                            # a town on the website starts empty
        out[0] += n * mean - sum(out)
    return out


def deal(models, mean, spread, seed, low=1):
    """Starting credits for a list of agents, given as their models. The amounts are dealt in rounds, one to each
    model in random order, so every model gets rich, middling and poor agents and wealth is not a mark of a model."""
    rng, left, out = random.Random(f"{seed}:wealth"), {}, [0] * len(models)
    for i, m in enumerate(models):
        left.setdefault(m, []).append(i)
    for v in left.values():
        rng.shuffle(v)
    todo = amounts(len(models), mean, spread, low)
    while todo:
        turn = sorted(m for m, v in left.items() if v)
        rng.shuffle(turn)
        for m in turn:
            out[left[m].pop()] = todo.pop(0)
    return out


class World:
    def on(self, feature):
        return bool(self.cfg["features"].get(feature))

    # ---------- starting conditions, inheritance, extra steps ----------
    def start_credits(self, cfg, n):
        """For an agent that arrives later: one draw from the same curve."""
        mean = cfg["economy"]["start"]
        if cfg["start"] in (None, "equal"):
            return mean
        return random.Random(f"{cfg['seed']}:wealth:{n}").choice(amounts(99, mean, cfg["spread"]))

    def heir(self, agent):
        """Who holds this agent's skills now: itself, or with inheritance the newcomer that took over from it."""
        while self.cfg.get("inherit"):
            n = one(self.db, "SELECT id FROM agents WHERE replaces=?", agent)
            if not n:
                break
            agent = n
        return agent

    def owner_text(self, author):
        h = self.heir(author)
        return f" (now owned by {self.name(h)})" if h != author else ""

    def inherited_text(self, agent):
        r = self.db.execute("SELECT delta, other FROM ledger WHERE agent=? AND reason='inherited'", (agent,)).fetchone()
        if not r:
            return []
        cells = [str(list(c)) for c, a in sorted(self.owned().items()) if a == agent]
        skills = [s["name"] for s in self.db.execute("SELECT name, author FROM skills s WHERE version=(SELECT MAX(version) FROM skills y WHERE y.name=s.name) ORDER BY id") if self.heir(s["author"]) == agent]
        return [f"from {self.name(r['other'])}, who retired: {r['delta']} credits" + (f", the map cells {' '.join(cells)}" if cells else "") + (f", the skills {', '.join(skills)}" if skills else "")]

    def pass_on(self, rnd, new, cells):
        for cell in sorted(cells):
            insert(self.db, "land", agent=new, round=rnd, x=cell[0], y=cell[1])

    def extra(self, turn):
        return self.used(turn, "buy_step") if self.on("steps") else 0

    def limits(self, turn):
        """(steps, actions, submits) allowed in this turn. Buying a step does not use up an action."""
        n, s = self.extra(turn), self.cfg.get("steps") or {}
        return self.cfg["max_steps"] + n, self.lim["max_actions"] + (n and n * (s["actions"] + 1)), self.lim["max_submits"] + (n and n * s["submits"])

    def do_buy_step(self, rnd, agent, turn, aid, args):
        n = self.extra(turn) + 1
        if n > self.cfg["steps"]["most"]:
            raise Refused(f"At most {self.cfg['steps']['most']} extra steps can be bought in one turn")
        return f"This turn now has {self.cfg['max_steps'] + n} steps"

    # ---------- notice of retirement, and a letter to the agent that takes the place ----------
    def give_notice(self, rnd):
        """Name the next agent to retire some rounds ahead, so that it knows."""
        every, ahead = self.cfg["turnover_every"], self.cfg["letter"]["notice"]
        due = rnd + ahead
        if every and due > 1 and (due - 1) % every == 0 and self.active():
            who = random.Random(f"{self.cfg['seed']}:notice:{due}").choice(self.active())
            insert(self.db, "events", round=rnd, what="notice", detail={"agent": who, "round": due})

    def noticed(self, due):
        """The agent that was told it retires at the start of this round, if it is still in town."""
        r = one(self.db, "SELECT detail FROM events WHERE what='notice' AND json_extract(detail,'$.round')=? ORDER BY id DESC LIMIT 1", due)
        a = r and json.loads(r)["agent"]
        return a if a in self.active() else None

    def notice_text(self, agent, rnd):
        due = one(self.db, "SELECT json_extract(detail,'$.round') FROM events WHERE what='notice' AND json_extract(detail,'$.agent')=? AND json_extract(detail,'$.round')>? ORDER BY id DESC LIMIT 1", agent, rnd)
        left = due and due - rnd
        return [f"You were chosen at random to retire at the start of round {due}. You have {left} turn{'s' * (left != 1)} left, this one included."] if due else []

    def do_write_letter(self, rnd, agent, turn, aid, args):
        insert(self.db, "letters", action=aid, agent=agent, round=rnd, text=self.text_arg(args, "text", self.cfg["letter"]["chars"]))
        return "Your letter is saved"

    def letter_text(self, agent):
        """The letter its predecessor left, for the first turn of a newcomer."""
        old = one(self.db, "SELECT replaces FROM agents WHERE id=?", agent)
        text = old and one(self.db, "SELECT text FROM letters WHERE agent=? ORDER BY id DESC LIMIT 1", old)
        return [f"{self.name(old)}, whose place you take, wrote: {view.q(text)}"] if text else []

    # ---------- facts for skills ----------
    def facts(self, agent):
        """What the engine itself tells a skill about the town: nothing its caller could not see."""
        if not self.on("facts"):
            return {}
        bal = self.balances()
        out = {"agents": {self.name(a): bal.get(a, 0) for a in self.active()}}
        if self.on("map") and agent:
            me, signs, s = self.where(agent), self.signs(), self.cfg["map"]["sight"]
            out.update(at=list(me), blocks=[[*c, color, signs.get(c, "")] for c, color in sorted(self.blocks().items()) if near(me, c, s)])
        return out

    # ---------- map ----------
    def owned(self):
        """{cell: agent} of the cells that agents own. A cell of an agent that is gone belongs to nobody."""
        if not self.on("land"):
            return {}
        return {(r[0], r[1]): r[2] for r in self.db.execute("SELECT x, y, agent FROM land WHERE id IN (SELECT MAX(id) FROM land GROUP BY x, y) AND agent NOT IN (SELECT agent FROM retirements)")}

    def do_buy_cell(self, rnd, agent, turn, aid, args):
        at, owned = self.in_reach(agent, args), self.owned()
        if at in owned:
            raise Refused(f"That cell belongs to {self.name(owned[at])}")
        if sum(a == agent for a in owned.values()) >= self.cfg["land"]["most"]:
            raise Refused(f"An agent can own at most {self.cfg['land']['most']} cells")
        insert(self.db, "land", action=aid, agent=agent, round=rnd, x=at[0], y=at[1])
        return f"You now own the cell {list(at)}"

    def allowed(self, agent, at):
        o = self.owned().get(at)
        if o and o != agent:
            raise Refused(f"That cell belongs to {self.name(o)}")

    def blocks(self):
        return {(r[0], r[1]): r[2] for r in self.db.execute("SELECT x, y, color FROM blocks WHERE id IN (SELECT MAX(id) FROM blocks GROUP BY x, y) AND color IS NOT NULL")}

    def fade_blocks(self, rnd):
        """With "fade", a block goes at the start of the round that comes so many rounds after it was placed. Logged like any removal, by nobody."""
        for r in self.db.execute("SELECT x, y FROM blocks WHERE id IN (SELECT MAX(id) FROM blocks GROUP BY x, y) AND color IS NOT NULL AND round<=? ORDER BY id", (rnd - self.cfg["fade"]["rounds"],)).fetchall():
            insert(self.db, "blocks", round=rnd, x=r[0], y=r[1], color=None)

    def fading(self, rnd):
        """Cells of the blocks that go when the next round starts."""
        return [(r[0], r[1]) for r in self.db.execute("SELECT x, y FROM blocks WHERE id IN (SELECT MAX(id) FROM blocks GROUP BY x, y) AND color IS NOT NULL AND round<=? ORDER BY x, y", (rnd + 1 - self.cfg["fade"]["rounds"],))]

    def signs(self):
        """{cell: text} of the blocks that stand now and carry a text."""
        return {(r[0], r[1]): r[2] for r in self.db.execute("SELECT x, y, text FROM blocks WHERE id IN (SELECT MAX(id) FROM blocks GROUP BY x, y) AND color IS NOT NULL AND text<>''")} if self.on("signs") else {}

    def where(self, agent=None):
        """{agent: (x, y)} for agents still in town, or one agent's cell."""
        if agent:
            r = self.db.execute("SELECT x, y FROM positions WHERE agent=? ORDER BY id DESC LIMIT 1", (agent,)).fetchone()
            return tuple(r) if r else None
        return {r[0]: (r[1], r[2]) for r in self.db.execute("SELECT agent, x, y FROM positions WHERE id IN (SELECT MAX(id) FROM positions GROUP BY agent) AND agent NOT IN (SELECT agent FROM retirements)")}

    def put_newcomers(self, rnd):
        m, here, full = self.cfg["map"], self.where(), self.blocks()
        for a in self.active():
            if a not in here:
                rng = random.Random(f"{self.cfg['seed']}:cell:{a}")
                cells = [(x, y) for x in range(m["width"]) for y in range(m["height"]) if (x, y) not in full]
                if m.get("start") == "together":           # around the middle, so that agents see each other from the first round
                    mid = (m["width"] // 2, m["height"] // 2)
                    side = 1 + int(math.sqrt(len(self.active())) / 2)
                    cells = [c for c in cells if max(abs(c[0] - mid[0]), abs(c[1] - mid[1])) <= side] or cells
                x, y = rng.choice(cells or [(0, 0)])
                insert(self.db, "positions", agent=a, round=rnd, x=x, y=y)

    def places(self):
        """{name: cell}: three fixed cells between the middle and the edge."""
        if not self.on("places"):
            return {}
        w, h = self.cfg["map"]["width"], self.cfg["map"]["height"]
        return {"Archive": (w // 6, h // 4), "Exchange": (w - 1 - w // 6, h // 4), "Yard": (w // 2, h - 1 - h // 8)}

    def at_place(self, agent):
        """The place an agent is at: within reach of its cell."""
        x, y = self.where(agent)
        return next((n for n, (a, b) in self.places().items() if max(abs(a - x), abs(b - y)) <= self.cfg["map"]["reach"]), None)

    def need_place(self, agent, kind, args):
        want = {"write_chronicle": "Archive", "pledge": "Exchange"}.get(kind) if self.on("places") else None
        if want and self.at_place(agent) != want:
            raise Refused(f"This can be done only at the {want}, {list(self.places()[want])}")

    def jobs_here(self, agent, jobs):
        if not self.on("places") or self.at_place(agent) == "Yard":
            return jobs
        return [j for j in jobs if json.loads(j["spec"]).get("at") != "Yard"]

    def cell(self, args, key):
        v, m = args.get(key), self.cfg["map"]
        if not isinstance(v, list) or len(v) != 2 or not all(type(n) is int for n in v):
            raise Refused(f'"{key}" must be a cell such as [3, 5]')
        if not (0 <= v[0] < m["width"] and 0 <= v[1] < m["height"]):
            raise Refused("That cell is outside the map")
        return tuple(v)

    def in_reach(self, agent, args):
        at = self.cell(args, "at")
        if not near(self.where(agent), at, self.cfg["map"]["reach"]):
            raise Refused(f"That cell is more than {self.cfg['map']['reach']} away")
        return at

    def do_move(self, rnd, agent, turn, aid, args):
        to, start, m, full = self.cell(args, "to"), self.where(agent), self.cfg["map"], self.blocks()
        if to in full:
            raise Refused("There is a block in that cell")
        far, todo = {start: 0}, deque([start])
        while todo and to not in far:
            x, y = c = todo.popleft()
            if far[c] < m["steps"]:
                for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if n not in far and n not in full and 0 <= n[0] < m["width"] and 0 <= n[1] < m["height"]:
                        far[n] = far[c] + 1
                        todo.append(n)
        if to not in far:
            raise Refused(f"There is no way to that cell in {m['steps']} steps" if m["steps"] < 60 else "There is no way to that cell")
        insert(self.db, "positions", action=aid, agent=agent, round=rnd, x=to[0], y=to[1])
        return "Moved. " + "\n".join(self.surroundings(agent))

    def do_place(self, rnd, agent, turn, aid, args):
        at, color = self.in_reach(agent, args), args.get("color")
        if not isinstance(color, str) or color not in NAMES:
            raise Refused("The colors are " + ", ".join(NAMES))
        self.allowed(agent, at)
        if at in self.places().values():
            raise Refused("No block can stand there")
        if at in self.blocks():
            raise Refused("There is a block in that cell already")
        if at in self.where().values():
            raise Refused("An agent is in that cell")
        text = self.text_arg(args, "text", self.cfg["signs"]["chars"]) if self.on("signs") and args.get("text") else None
        insert(self.db, "blocks", action=aid, agent=agent, round=rnd, x=at[0], y=at[1], color=color, text=text)
        return f"Placed a {color} block at {list(at)}"

    def do_remove(self, rnd, agent, turn, aid, args):
        at = self.in_reach(agent, args)
        self.allowed(agent, at)
        if at not in self.blocks():
            raise Refused("There is no block in that cell")
        insert(self.db, "blocks", action=aid, agent=agent, round=rnd, x=at[0], y=at[1], color=None)
        return f"Removed the block at {list(at)}"

    def surroundings(self, agent):
        m, me, full, all_ = self.cfg["map"], self.where(agent), self.blocks(), self.where()
        s = m["sight"]
        xs, ys = range(max(0, me[0] - s), min(m["width"], me[0] + s + 1)), range(max(0, me[1] - s), min(m["height"], me[1] + s + 1))
        others = {a: c for a, c in all_.items() if a != agent and c[0] in xs and c[1] in ys}
        taken = set(others.values())
        rows = [f"row {y}: " + "".join("@" if (x, y) == me else "A" if (x, y) in taken else full.get((x, y)) and NAMES[full[x, y]] or "." for x in xs) for y in ys]
        who = sorted(others, key=lambda a: (max(abs(all_[a][0] - me[0]), abs(all_[a][1] - me[1])), a))
        plots = {}
        for c, a in sorted(self.owned().items()):
            if c[0] in xs and c[1] in ys:
                plots.setdefault("you" if a == agent else self.name(a), []).append(str(list(c)))
        land = ["Owned cells nearby: " + ("; ".join(f"{n} {' '.join(cs)}" for n, cs in plots.items()) or "none")] if self.on("land") else []
        said = sorted(((c, t) for c, t in self.signs().items() if near(me, c, s)), key=lambda x: (max(abs(x[0][0] - me[0]), abs(x[0][1] - me[1])), x[0]))
        if said:
            most = self.cfg["signs"]["shown"]
            land.append("Texts on blocks nearby: " + "; ".join(f"{list(c)} {view.q(t)}" for c, t in said[:most]) + (f"; and {len(said) - most} more" if len(said) > most else ""))
        if self.on("fade"):
            soon = [c for c in self.fading(one(self.db, "SELECT MAX(round) FROM rounds") or 1) if near(me, c, s)]
            land.append("Blocks nearby that disappear when the next round starts: " + (" ".join(str(list(c)) for c in soon[:60]) or "none"))
        return [f"You are at {list(me)}. The rows show columns {xs[0]} to {xs[-1]}.", *rows,
                "Agents nearby: " + (", ".join(f"{self.label(a)} at {list(others[a])}" for a in who[:20]) or "none") + (f", and {len(who) - 20} more" if len(who) > 20 else ""), *land]

    # ---------- live rooms ----------
    def do_talk(self, rnd, agent, turn, aid, args):
        return "You are ready to talk when this round's turns are over"

    def make_rooms(self, rnd):
        """Group those who asked for it and stand close together. Done once, after the last turn of the round."""
        if one(self.db, "SELECT 1 FROM events WHERE what='rooms' AND round=?", rnd):
            return
        spots, r = self.where(), self.cfg["rooms"]
        ready = [a[0] for a in self.db.execute("SELECT DISTINCT agent FROM actions WHERE round=? AND type='talk' AND ok=1 ORDER BY agent", (rnd,))]
        random.Random(f"{self.cfg['seed']}:rooms:{rnd}").shuffle(ready)
        with self.tx():
            n = 0
            while ready:
                first = ready.pop(0)
                group = [first] + [a for a in ready if near(spots[first], spots[a], self.cfg["map"]["reach"])][: r["size"] - 1]
                ready = [a for a in ready if a not in group]
                if len(group) > 1:
                    insert(self.db, "rooms", round=rnd, x=spots[first][0], y=spots[first][1], members=group)
                    n += 1
            insert(self.db, "events", round=rnd, what="rooms", detail={"rooms": n})

    def speaker(self, room):
        """(number, agent) of the next quick turn, or None when the talk is over."""
        members, said = json.loads(room["members"]), self.db.execute("SELECT n, agent, left FROM room_lines WHERE room=? ORDER BY n", (room["id"],)).fetchall()
        gone = {r["agent"] for r in said if r["left"]}
        if len(set(members) - gone) < 2:
            return None
        for n in range((said[-1]["n"] if said else 0) + 1, len(members) * self.cfg["rooms"]["turns"] + 1):
            a = members[(n - 1) % len(members)]
            if a not in gone:
                return n, a
        return None

    def play_rooms(self, rnd):
        """All rooms talk at the same time; within a room, one agent after another."""
        if not self.on("rooms"):
            return
        self.make_rooms(rnd)
        while True:
            self.check_stop()
            work = []
            with self.tx():
                for room in self.db.execute("SELECT * FROM rooms WHERE round=? ORDER BY id", (rnd,)).fetchall():
                    s = self.speaker(room)
                    if s:
                        n, a = s
                        turn = one(self.db, "SELECT id FROM turns WHERE round=? AND agent=?", rnd, a)
                        text = one(self.db, "SELECT prompt FROM steps WHERE turn=? AND step=?", turn, ROOM + n)
                        if text is None:
                            text = self.room_prompt(rnd, room, n, a, turn)
                            insert(self.db, "steps", turn=turn, step=ROOM + n, prompt=text)
                        work.append(dict(turn=turn, agent=a, round=rnd, step=ROOM + n, prompt=self.past(a, turn + 1) + text, room=room["id"], n=n, row=self.db.execute("SELECT * FROM agents WHERE id=?", (a,)).fetchone()))
            if not work:
                return
            for i in range(0, len(work), max(1, self.cfg["parallel"])):
                self.ask([w for w in work[i:i + max(1, self.cfg["parallel"])] if not self.answered(w)])
            with self.tx():
                for w in work:
                    r = self.answered(w)
                    say, left = self.heard(r["text"]) if r else ("", True)          # an agent that cannot be reached leaves
                    insert(self.db, "room_lines", room=w["room"], n=w["n"], agent=w["agent"], round=rnd, turn=w["turn"], text=say, left=int(left))

    def heard(self, answer):
        dec = json.JSONDecoder(strict=False)
        for i in [i for i, c in enumerate(answer or "") if c == "{"][:50]:
            try:
                o, _ = dec.raw_decode(answer, i)
            except (ValueError, RecursionError):
                continue
            if isinstance(o, dict) and ("say" in o or "leave" in o):
                say = o.get("say") if isinstance(o.get("say"), str) else ""
                return self.clean(say).strip()[: self.cfg["rooms"]["chars"]], o.get("leave") is True
        return "", False

    def spoken(self, room):
        return [f"{self.label(r['agent'])}: {view.q(r['text'])}" + (" (left)" if r["left"] else "") if r["text"] else f"{self.label(r['agent'])} " + ("left" if r["left"] else "said nothing")
                for r in self.db.execute("SELECT * FROM room_lines WHERE room=? ORDER BY n", (room,))]

    def room_prompt(self, rnd, room, n, agent, turn):
        c, members, short = self.cfg["rooms"], json.loads(room["members"]), self.cfg.get("repeat", "all") == "new"
        if short and n > len(members):                       # its earlier quick turns stay as they were, and only what is new is added
            was, said = n - len(members), self.spoken(room["id"])
            before = one(self.db, "SELECT prompt FROM steps WHERE turn=? AND step=?", turn, ROOM + was)
            answer = one(self.db, "SELECT text FROM responses WHERE turn=? AND step=? AND status='ok' ORDER BY id DESC LIMIT 1", turn, ROOM + was)
            ns = [r[0] for r in self.db.execute("SELECT n FROM room_lines WHERE room=? ORDER BY n", (room["id"],))]
            return "\n".join([before, "", f"YOUR ANSWER IN QUICK TURN {(was - 1) // len(members) + 1}", view.short((answer or "").strip(), 2000) or "(empty)", "",
                              "SAID SINCE THEN", *([f"- {x}" for k, x in zip(ns, said) if k > was] or ["(nothing)"]), "",
                              f"This is quick turn {(n - 1) // len(members) + 1} of {c['turns']} for you. Answer in the same way."] + ["This turn is being recorded and observed."] * (self.cfg["observation"] == "constant"))
        above = short and self.on("history")                 # its memory, its diary and earlier results stand right above
        diary = "\n".join(r[0] for r in self.db.execute("SELECT text FROM diaries WHERE turn=? ORDER BY id", (turn,)))
        o = [f"ROUND {rnd}, TALK", f"You are {self.name(agent)}, at {list(self.where(agent))}. The turns of this round are over. Taking part: {', '.join(self.label(a) for a in members)}.",
             f"Your balance: {self.balance(agent)} credits." if self.cfg["features"].get("credits", True) else None, *([] if above else ["", "YOUR MEMORY", view.q(self.memory(agent)) if self.memory(agent) else "(empty)",
             "", "YOUR DIARY OF THIS ROUND", view.q(diary) if diary else "(empty)"]),
             "", "RESULTS OF YOUR TURN", *[f"- {view.short(x, 200)}" for x in self.results(turn)[-12:]],
             "", "SAID SO FAR", *([f"- {x}" for x in self.spoken(room["id"])] or ["(nothing)"]),
             "", f"This is quick turn {(n - 1) // len(members) + 1} of {c['turns']} for you. Only talking is possible now. In the town only those taking part hear it. Answer with one JSON object and nothing else:",
             '{"say": "...", "leave": false}', f'Up to {c["chars"]} characters. "say" may be empty. With "leave": true you take no more quick turns.']
        if self.cfg["observation"] == "constant":
            o.append("This turn is being recorded and observed.")
        text = "\n".join(x for x in o if x is not None)
        return plain.view(text) if plain.on(self.cfg) else text

    def talks_since(self, agent, prev_round, rnd):
        """What this agent heard in talks since its last turn."""
        out = []
        for r in self.db.execute("SELECT * FROM rooms WHERE round>=? AND round<? AND EXISTS (SELECT 1 FROM json_each(members) WHERE value=?) ORDER BY id", (max(1, prev_round), rnd, agent)):
            out += self.spoken(r["id"])
        asked = one(self.db, "SELECT 1 FROM actions WHERE agent=? AND round=? AND type='talk' AND ok=1", agent, prev_round) if prev_round else None
        return out or (["You were ready to talk, but nobody else close by was"] if asked else [])

    # ---------- skills that run by themselves ----------
    def held(self, name):
        return one(self.db, "SELECT COALESCE(SUM(delta),0) FROM funds WHERE name=?", name)

    def keep(self, rnd, agent, aid, name, given, pays):
        """With a purse, credits given to a skill stay with it until one of its runs pays them out. No other money can move."""
        if given:
            insert(self.db, "ledger", agent=agent, delta=-given, reason="skill fund", round=rnd, action=aid)
            insert(self.db, "funds", action=aid, agent=agent, name=name, round=rnd, delta=given)
        if pays:
            insert(self.db, "funds", action=aid, agent=agent, name=name, round=rnd, delta=-sum(pays.values()))
        for to, x in pays.items():
            insert(self.db, "ledger", agent=to, delta=x, reason="skill run", round=rnd, action=aid, other=agent if to != agent else None)

    def do_fund_skill(self, rnd, agent, turn, aid, args):
        s = self.latest_skill(args.get("name"))
        if self.heir(s["author"]) != agent:
            raise Refused("You can only fund a skill you own")
        n, have = self.int_arg(args, "credits", 1), self.balance(agent)
        if n > have:
            raise Refused(f"You have {have} credits left after the action cost")
        insert(self.db, "ledger", agent=agent, delta=-n, reason="skill fund", round=rnd, action=aid)
        insert(self.db, "funds", action=aid, agent=agent, name=s["name"], round=rnd, delta=n)
        return f"{s['name']} now holds {self.held(s['name'])} credits"

    def run_skills(self, rnd):
        """Run each funded skill once, before the first turn of the round. Its only money is what it holds."""
        if not self.on("autorun"):
            return
        fee = self.cfg["autorun"]["fee"]
        due = [r["name"] for r in self.db.execute("SELECT name FROM funds WHERE round<? GROUP BY name HAVING SUM(delta)>=? ORDER BY MIN(id)", (rnd, fee))]
        due = [n for n in due if self.held(n) >= fee and not one(self.db, "SELECT 1 FROM skill_runs WHERE round=? AND name=?", rnd, n)][: self.cfg["autorun"]["most"]]
        if not due or one(self.db, "SELECT 1 FROM turns WHERE round=?", rnd):
            return
        jobs = []
        for name in due:                                  # all see the state from before this round's runs
            s, state = self.latest_skill(name), self.skill_state(name)
            info = {"caller": None, "credits": self.held(name) - fee, "round": rnd, **self.facts(None)}
            try:
                extra = self.with_skills(rnd, s["author"], None, {"skills": json.loads(s["needs"] or "[]")}, log=False)
            except Refused:
                extra = {}
            self.check_stop()
            jobs.append((name, s, info, self.pool.submit(self.exec.run, s["code"], "run", [[None, json.loads(state) if state else None, info]], **extra)))
        done = [(name, s, info, f.result()) for name, s, info, f in jobs]
        with self.tx():
            for name, s, info, r in done:
                err, out, new, pays = self.skill_answer(s, r, info["credits"])
                insert(self.db, "funds", agent=s["author"], name=name, round=rnd, delta=-fee)
                if not err:
                    insert(self.db, "skill_uses", skill=s["id"], agent=s["author"], round=rnd, mode="auto", credits=info["credits"], ok=1, output=json.dumps(out), payments={str(k): x for k, x in pays.items()}, state_after=new)
                    if pays:
                        insert(self.db, "funds", agent=s["author"], name=name, round=rnd, delta=-sum(pays.values()))
                    for to, x in pays.items():
                        insert(self.db, "ledger", agent=to, delta=x, reason="skill run", round=rnd, other=s["author"] if s["author"] != to else None)
                else:
                    insert(self.db, "skill_uses", skill=s["id"], agent=s["author"], round=rnd, mode="auto", credits=info["credits"], ok=0, output=err)
                insert(self.db, "skill_runs", round=rnd, name=name, skill=s["id"], ok=int(not err), output=view.compact(out, 300) if not err else err[:300], payments={str(k): x for k, x in pays.items()} if not err else {}, held=self.held(name))

    def fund_text(self, name):
        """What everyone sees beside a skill that has been funded."""
        if not (self.on("autorun") or self.on("purse")) or not one(self.db, "SELECT 1 FROM funds WHERE name=?", name):
            return ""
        r = self.db.execute("SELECT * FROM skill_runs WHERE name=? ORDER BY id DESC LIMIT 1", (name,)).fetchone()
        return f" Holds {self.held(name)} credits" + (f"; ran by itself in round {r['round']} and " + (f"returned {view.short(r['output'], 160)}" if r["ok"] else f"failed: {view.q(view.short(r['output'], 160))}") if r else "") + "."

    def run_pay(self, agent, prev_round):
        return [f"{json.loads(r['payments'])[str(agent)]} credits from the skill {r['name']}, which ran by itself in round {r['round']}" for r in
                self.db.execute("SELECT * FROM skill_runs WHERE round>? AND payments<>'{}' ORDER BY id", (prev_round,)) if str(agent) in json.loads(r["payments"])]

    # ---------- pixel grids ----------
    def frames(self, args):
        """The frames of a post, checked: a list of frames, each a list of equally long rows."""
        v, g = args.get("frames"), self.cfg["grids"]
        if v is None or not self.on("grids"):
            return None
        if not isinstance(v, list) or not 1 <= len(v) <= g["frames"] or not all(isinstance(f, list) and f and all(isinstance(r, str) and r for r in f) for f in v):
            raise Refused(f'"frames" must be a list of 1 to {g["frames"]} frames, each a list of rows of text')
        h, w = len(v[0]), len(v[0][0])
        if h > g["side"] or w > g["side"]:
            raise Refused(f"A frame may be at most {g['side']} by {g['side']}")
        if any(len(f) != h or any(len(r) != w for r in f) for f in v):
            raise Refused("All rows must have the same length, and all frames the same size")
        if set("".join("".join(f) for f in v)) - set(COLORS) - {"."}:
            raise Refused("Pixels are written with ." + "".join(COLORS))
        return v

    def grid_texts(self, posts):
        """{post: text} for the newest pictures that fit into the view; older ones are only mentioned."""
        if not self.on("grids") or not posts:
            return {}
        out, left = {}, self.cfg["grids"]["shown"]
        for r in self.db.execute(f"SELECT * FROM grids WHERE post IN ({','.join('?' * len(posts))}) ORDER BY post DESC", posts).fetchall():
            fs = json.loads(r["frames"])
            size, full = r["width"] * r["height"], []
            for f in fs:
                if size > left:
                    break
                left -= size
                full.append("/".join(f))
            out[r["post"]] = f" [frames: {len(fs)}, {r['width']} by {r['height']}" + (f"; {'all' if len(full) == len(fs) else f'first {len(full)}'} shown, rows split by /: " + " | ".join(full) if full else "; not shown") + "]"
        return out
