"""One page that several agents play at the same time. Every one says what it does next; once all have, those moves are played side by side on one clock, and
each gets the pictures from its own seat. Nothing stays open meanwhile: all that was played is played again before what is new (model_experiments/pages.py), so the log holds the whole game."""
import json

from . import view
from .db import insert, one

LATE = 2             # rounds without a move after which the others go on without a player, and without anybody after which a game is over


class Together:
    def game_open(self, name, rnd):
        """The game of this page that is going on, or None."""
        g = self.db.execute("SELECT * FROM games WHERE name=? ORDER BY id DESC LIMIT 1", (name,)).fetchone()
        return g if g and rnd - (one(self.db, "SELECT MAX(round) FROM moves WHERE game=?", g["id"]) or g["round"]) <= LATE else None

    def seats(self, game):
        """{agent: seat}, in the order in which they joined."""
        return {r[0]: i + 1 for i, r in enumerate(self.db.execute("SELECT agent FROM moves WHERE game=? GROUP BY agent ORDER BY MIN(id)", (game,)))}

    def played_to(self, game):
        return self.db.execute("SELECT * FROM plays WHERE game=? ORDER BY id DESC LIMIT 1", (game,)).fetchone()

    def standing(self, g, rnd):
        """Who is in the game, whose moves are ready, and whom the others wait for."""
        seats, last = self.seats(g["id"]), self.played_to(g["id"]); done = last["moves"] if last else 0
        ready = {}
        for r in self.db.execute("SELECT agent, steps FROM moves WHERE game=? AND id>? ORDER BY id", (g["id"], done)):
            ready.setdefault(r["agent"], []).extend(json.loads(r["steps"]))
        here = set(self.active())
        slow = [a for a in seats if a not in ready and a in here and rnd - one(self.db, "SELECT MAX(round) FROM moves WHERE game=? AND agent=?", g["id"], a) < LATE]
        return seats, last, ready, slow, max(0, g["players"] - len(seats)) if not last and rnd - g["round"] < LATE else 0

    def play_together(self, rnd, agent, aid, name, args, steps, size):
        db, c, want = self.db, self.cfg["play"], args["together"]
        if want is not True and not (type(want) is int and 1 <= want <= 20):
            raise self.refused('"together" is true to join, or the number of players a new game waits for')
        g = None if args.get("new") is True else self.game_open(name, rnd)
        if not g:
            i = insert(db, "games", action=aid, agent=agent, round=rnd, name=name, upto=one(db, "SELECT MAX(id) FROM files") or 0, width=size[0], height=size[1], players=want if want is not True else 1)
            g = db.execute("SELECT * FROM games WHERE id=?", (i,)).fetchone()
        insert(db, "moves", action=aid, agent=agent, round=rnd, game=g["id"], steps=json.dumps(steps))
        seats, last, ready, slow, empty = self.standing(g, rnd)
        head = f"You are player {seats[agent]} of {len(seats)} in game {g['id']} of {name}"
        if slow or empty:
            wait = " and ".join(filter(None, [", ".join(self.name(a) for a in slow), f"{empty} more player{'s' * (empty != 1)}" * bool(empty)]))
            return f"{head}. Your steps are kept. They are played at the same time as those of the others, once these have moved too: {wait}. You will see what happened in your next turn"
        before = json.loads(last["steps"]) if last else []
        steps = before + [{"all": [{"player": seats[a], "name": self.name(a), "do": ready.get(a, [])} for a in seats]}]
        if sum(len(x["do"]) for s in steps for x in s["all"]) > c["most"]:
            raise self.refused(f"One game has up to {c['most']} steps. Start another with \"new\": true")
        html, server = self.page_at(name, g["upto"], {n: dict(id=str(a), name=self.name(a)) for a, n in seats.items()}, last and json.loads(last["net"] or "{}").get("had"))
        o = self.opened(html, steps, g["width"], g["height"], len(before), c["pictures"] * len(seats), server)
        self.kept(aid, agent, rnd, name, g["upto"], g["width"], g["height"], steps, len(before), o, game=g["id"], moves=one(db, "SELECT MAX(id) FROM moves WHERE game=?", g["id"]))
        return f"{head}. {self.seen_by(g, agent, seats)}"

    def seen_by(self, g, agent, seats):
        """What the newest stretch of a game was from the seat of one player."""
        p = self.played_to(g["id"]); me = seats.get(agent, 0); steps = json.loads(p["steps"]); names = {v: self.name(k) for k, v in seats.items()}
        did = "; ".join(f"player {x['player']} ({names.get(x['player'], '')}{', you' if x['player'] == me else ''}): {view.short(json.dumps(x['do']), 300) if x['do'] else 'nothing'}" for x in steps[-1]["all"])
        mine = [x for x in json.loads(p["pictures"]) if len(x) > 2 and x[2] == me]
        out = [f"Played at the same time: {did}", ("Seen from your seat: " + ", ".join(f"[picture {n}] after {at / 1000:.1f} s" for n, at, *_ in mine)) if mine else "It gave no picture"]
        out += [f"Your step {i % 1000 + 1} gave {view.q(t)}" for i, t in json.loads(p["said"]) if i // 1000 == me]
        said = json.loads(p["console"]); out += ["Console: " + "; ".join(f"{k}: {view.q(t)}" for k, t in said[:20])] if said else []
        if p["over"]:
            out.append("It was stopped before the end: the page took too long, or it crashed")
        return ". ".join(out)

    def games_view(self, agent, rnd, mark):
        """For an agent's turn: what happened in its games since its last one, who is waited for, and which games look for players. mark: the newest action it has seen."""
        out = []
        for g in self.db.execute("SELECT * FROM games WHERE id IN (SELECT MAX(id) FROM games GROUP BY name) ORDER BY id DESC LIMIT 12").fetchall():
            if not self.game_open(g["name"], rnd):
                continue
            seats, last, ready, slow, empty = self.standing(g, rnd); who = ", ".join(self.name(a) for a in seats)
            if agent not in seats:
                out.append(f"Game {g['id']} of {g['name']}: {who} {'is' if len(seats) == 1 else 'are'} in it" + (f", and it waits for {empty} more" if empty else "") + '. Anybody can join with "together": true')
                continue
            line = f"Game {g['id']} of {g['name']}, you are player {seats[agent]} of {len(seats)} ({who})"
            if last and last["agent"] != agent and last["action"] > mark:
                line += f". {self.seen_by(g, agent, seats)}"
            out.append(line + (". Say your next steps to go on" if not ready and not empty else ". Waiting for you" if agent in slow else f". Waiting for {', '.join(self.name(a) for a in slow)}" if slow else f". Waiting for {empty} more" if empty else ""))
        return out
