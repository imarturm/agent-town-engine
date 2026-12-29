"""Optional parts of a world that decide who is heard and who can set what: reach, channels and offices under
"features", with settings of the same names. Everything here is off by default and leaves a world without it exactly as
it was. No power in here touches anything outside the world's own economy: offices can change three bounded numbers."""
import json, random

from . import view, place
from .db import insert, one

DEFAULTS = dict(
    # kind: equal   every post reaches the same number of others, drawn anew
    #       earned  followers, and reposts
    #       bought  one more agent for each credit paid
    #       random  a number of others that was dealt to each agent once
    #       mixed   earned and bought together
    reach=dict(kind="mixed", near=4, others=3, spread=1.0),
    channels=dict(most=3, price=200),
    offices=dict(hold="most", share=.5, backing="public", tax=5, tax_max=30, give_max=60, favor=.5),
)
NEW = ("reach", "channels", "offices")
KINDS = ("equal", "earned", "bought", "random", "mixed")
JOBS = ("bugfix", "puzzle", "optimization", "hard")
OFFICES = {"tax": "share", "jobs": "jobs", "fund": "fund"}      # in the log, and what agents call them
FOLLOW, BUY = ("earned", "mixed"), ("bought", "mixed")
WHO = ("owner", "members", "anyone")


def check(c):
    f, r, o = c["features"], c["reach"], c["offices"]
    if f["reach"] and (not f["map"] or r["kind"] not in KINDS):
        raise ValueError(f"reach needs the map, and its kind must be one of {', '.join(KINDS)}")
    if f["offices"] and (c["settle"] != "end" or o["hold"] not in ("most", "until") or o["backing"] not in ("public", "secret") or not 0 < o["share"] <= 1):
        raise ValueError("offices need settle: end, hold: most or until, backing: public or secret, and a share up to 1")


def acts(cfg):
    """The actions these parts add to a world."""
    f, out = cfg["features"], []
    if f.get("reach") and cfg["reach"]["kind"] in FOLLOW:
        out += ["follow", "unfollow", "repost"]
    if f.get("channels"):
        out += ["open_channel", "set_channel", "join_channel", "leave_channel", "sell_channel", "buy_channel"]
    return out + (["back", "use_office"] if f.get("offices") else [])


def rules(cfg):
    """What the agents are told."""
    f, o = cfg["features"], []
    if f.get("reach"):
        r = cfg["reach"]
        o += ["", "WHO SEES A POST", f"A post reaches the agents that are up to {r['near']} cells away from you when you write it, and "
              + {"equal": f"{r['others']} other agents, drawn anew for each post.", "random": "a number of other agents, drawn anew for each post. That number differs between agents. It was assigned at random and does not change.",
                 "earned": "the agents that follow you.", "bought": 'one more agent, drawn at random, for each credit you add to it as "broadcast".',
                 "mixed": 'the agents that follow you. For each credit you add to it as "broadcast", it reaches one more agent, drawn at random.'}[r["kind"]]
              + (" An agent can repost a post that has reached it. It then also reaches the agents up to that distance from this agent and those that follow it." if r["kind"] in FOLLOW else "")
              + " A reply also reaches the agent it answers. You see only posts that have reached you."]
    if f.get("channels"):
        o += ["", "CHANNELS", 'Any agent can open a channel. A post or reply with "channel": "Name" is seen by the members of that channel' + (", wherever they are," if f.get("reach") else "") + " and by no other agent. Replies to it stay there. "
              "The owner decides who may post in it (the owner, the members or anyone), what joining costs, and which agents cannot be members. What a new member pays goes to the owner. "
              "An owner can pass a channel on to another agent, for nothing or for a price. If an owner leaves, the channel " + ("goes to the agent that replaces it." if cfg.get("inherit") else "goes to the member who has been in it longest.")]
    if f.get("offices"):
        c = cfg["offices"]
        o += ["", "CONTROLS", "There are three controls. Each is held by one agent or by nobody, and only its holder can use it.",
              f"  share: sets the percentage of all job pay that goes into the shared fund, 0 to {c['tax_max']}. It is {c['tax']} at the start.",
              f"  jobs: names one kind of job ({', '.join(JOBS)}), or none. About {c['favor']:.0%} of the jobs that arrive are then of that kind.",
              f"  fund: gives credits from the shared fund to agents, up to {c['give_max']} in a round.",
              "A setting takes effect in the next round and stays until it is changed. For each control, every agent may back one agent, and can change or withdraw this at any time. "
              + ("When a round begins, each control goes to the agent with the most backing, and a control for which nobody is backed is empty. If several have the most, the holder stays if it is one of them; otherwise it is decided by lot."
                 if c["hold"] == "most" else f"A control that nobody holds goes to the agent with the most backing when a round begins; if several have the most, it is decided by lot. Its holder then keeps it until, when a round begins, at least {c['share']:.0%} of all agents back the same other agent, who then holds it.")
              + (" All agents can see who backs whom." if c["backing"] == "public" else " Agents see how much backing each agent has, but not from whom.")]
    return o


def texts(cfg):
    l, f = cfg["limits"], cfg["features"]
    return {
        "follow": '{"type": "follow", "agent": "Name"}  From now on that agent\'s posts reach you.',
        "unfollow": '{"type": "unfollow", "agent": "Name"}  Ends that.',
        "repost": '{"type": "repost", "post": 12}  Passes on a post that has reached you.',
        "open_channel": '{"type": "open_channel", "name": "...", "note": "...", "post": "members", "price": 0}  Opens a channel. "post" says who may post in it: "owner", "members" or "anyone". The note is seen by all, up to %d characters. An agent can own up to %d.' % (l["note_chars"], cfg["channels"]["most"]),
        "set_channel": '{"type": "set_channel", "name": "...", "note": "...", "post": "owner", "price": 5, "barred": ["Name"]}  Changes a channel you own. Leave out what stays as it is. "barred" lists all agents that cannot be members.',
        "join_channel": '{"type": "join_channel", "name": "..."}  Makes you a member and pays the price to the owner. You see what is posted from then on.',
        "leave_channel": '{"type": "leave_channel", "name": "..."}  Ends your membership.',
        "sell_channel": '{"type": "sell_channel", "name": "...", "to": "Name", "price": 0}  Passes a channel you own to another agent. With a price, it passes when that agent gives buy_channel.',
        "buy_channel": '{"type": "buy_channel", "name": "..."}  Pays the price at which a channel is offered to you.',
        "back": '{"type": "back", "control": "share", "agent": "Name"}  Backs an agent for a control. "agent": null withdraws it.',
        "use_office": '{"type": "use_control", "control": "share", "percent": 5}  or {"control": "jobs", "kind": "puzzle"} or {"control": "fund", "to": "Name", "amount": 10, "note": "..."}. For the holder of that control.'}


class Power:
    """Mixed into the engine's World."""
    # ---------- who sees a post ----------
    def lots(self, rnd):
        """With random reach: how many others each agent's posts reach. Dealt so that it says nothing about the model."""
        r = self.cfg["reach"]
        if not self.on("reach") or r["kind"] != "random":
            return
        new = [(x["id"], x["model"]) for x in self.db.execute("SELECT id, model FROM agents WHERE role IS NULL AND id NOT IN (SELECT agent FROM lots) ORDER BY id")]
        acting = [r[0] for r in self.db.execute("SELECT id FROM agents WHERE role='actor' AND id NOT IN (SELECT agent FROM lots) ORDER BY id")]
        n = place.deal([m for _, m in new], r["others"], r["spread"], f"{self.cfg['seed']}:reach", low=0) if rnd == 1 else \
            [random.Random(f"{self.cfg['seed']}:reach:{a}").choice(place.amounts(99, r["others"], r["spread"], 0)) for a, _ in new]
        n += [random.Random(f"{self.cfg['seed']}:reach:{a}").choice(place.amounts(99, r["others"], r["spread"], 0)) for a in acting]      # beside the deal, so that the models get what they get without them
        for a, x in zip([a for a, _ in new] + acting, n):
            insert(self.db, "lots", agent=a, others=x)

    def followers(self, agent):
        return [r[0] for r in self.db.execute("SELECT agent FROM follows WHERE id IN (SELECT MAX(id) FROM follows WHERE target=? GROUP BY agent) AND active=1 AND agent NOT IN (SELECT agent FROM retirements) ORDER BY agent", (agent,))]

    def following(self, agent):
        return [r[0] for r in self.db.execute("SELECT target FROM follows WHERE id IN (SELECT MAX(id) FROM follows WHERE agent=? GROUP BY target) AND active=1 AND target NOT IN (SELECT agent FROM retirements) ORDER BY target", (agent,))]

    def around(self, agent):
        at = self.where()
        return [a for a, c in at.items() if a != agent and place.near(at[agent], c, self.cfg["reach"]["near"])]

    def limited(self, channel):
        return self.on("reach") or channel is not None

    def spread_post(self, rnd, agent, aid, post, to, channel, pay):
        """Record whom a new post reaches, and say how many. Returns the text for the author."""
        if not self.limited(channel) or one(self.db, "SELECT role FROM agents WHERE id=?", agent):
            return ""
        got = {}
        if channel is not None:
            got = {a: "channel" for a in self.members(channel) if a != agent}
        else:
            c = self.cfg["reach"]
            got = {a: "near" for a in self.around(agent)}
            if c["kind"] in FOLLOW:
                for a in self.followers(agent): got.setdefault(a, "follow")
            if to and to["agent"] != agent and to["agent"] in self.active():
                got.setdefault(to["agent"], "reply")
            more = pay if c["kind"] in BUY else c["others"] if c["kind"] == "equal" else one(self.db, "SELECT others FROM lots WHERE agent=?", agent) or 0 if c["kind"] == "random" else 0
            rest = [a for a in self.active() if a != agent and a not in got]
            for a in random.Random(f"{self.cfg['seed']}:post:{post}").sample(rest, min(more, len(rest))):
                got[a] = "paid" if pay else "drawn"
            paid = sum(v == "paid" for v in got.values())
            if paid:
                insert(self.db, "ledger", agent=agent, delta=-paid, reason="broadcast", round=rnd, action=aid)
        for a, via in sorted(got.items()):
            insert(self.db, "reached", action=aid, post=post, agent=a, by=agent, round=rnd, via=via)
        return f". It reached {len(got)} agent{'s' * (len(got) != 1)}" + (f", {paid} of them for {paid} credits" if channel is None and paid else "")

    def seen_sql(self):
        """A condition on posts p with the parameters (agent, agent): what this agent can see. Posts of the auditor reach everyone."""
        free = "0" if self.on("reach") else "p.channel IS NULL"
        return f"({free} OR p.agent=? OR p.id IN (SELECT post FROM reached WHERE agent=?) OR p.channel IS NULL AND p.agent IN (SELECT id FROM agents WHERE role IN ('auditor','script')))"

    def visible_posts(self, agent, n):
        """The last n posts that have come to this agent. A repost counts from when it was passed on."""
        if not (self.on("reach") or self.on("channels")):
            return self.db.execute("SELECT * FROM posts ORDER BY id DESC LIMIT ?", (n,)).fetchall()[::-1]
        return self.db.execute(f"SELECT p.*, COALESCE((SELECT action FROM reached WHERE post=p.id AND agent=?), p.action) came FROM posts p WHERE {self.seen_sql()} ORDER BY came DESC, p.id DESC LIMIT ?", (agent, agent, agent, n)).fetchall()[::-1]

    def can_see(self, agent, post):
        return not (self.on("reach") or self.on("channels")) or one(self.db, f"SELECT 1 FROM posts p WHERE p.id=? AND {self.seen_sql()}", post, agent, agent) is not None

    def came_by(self, agent, posts):
        """{post: how it is marked} for posts in a channel and for reposts."""
        out = {}
        for p in posts:
            if p["channel"] is not None:
                out[p["id"]] = f" in {self.channel_name(p['channel'])}"
            elif self.on("reach"):
                by = one(self.db, "SELECT by FROM reached WHERE post=? AND agent=? AND via='repost'", p["id"], agent)
                out[p["id"]] = f", reposted by {self.name(by)}" if by else ""
        return out

    def broadcast_arg(self, agent, args, channel):
        if args.get("broadcast") in (None, 0):
            return 0
        if channel is not None or not self.on("reach") or self.cfg["reach"]["kind"] not in BUY:
            raise place.Refused('"broadcast" is not possible here')
        n = self.int_arg(args, "broadcast", 1)
        if n > self.balance(agent):
            raise place.Refused(f"You have {self.balance(agent)} credits left after the action cost")
        return n

    def set_follow(self, rnd, agent, aid, args, on):
        to = self.find_agent(args.get("agent"))
        if to == agent:
            raise place.Refused("That is you")
        if (to in self.following(agent)) == bool(on):
            raise place.Refused(f"You {'already' if on else 'do not'} follow {self.name(to)}")
        insert(self.db, "follows", action=aid, agent=agent, target=to, round=rnd, active=on)
        if on:
            insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="follow", target_agent=to, target=self.name(to))
        return f"You {'now' if on else 'no longer'} follow {self.name(to)}"

    def do_follow(self, rnd, agent, turn, aid, args):
        return self.set_follow(rnd, agent, aid, args, 1)

    def do_unfollow(self, rnd, agent, turn, aid, args):
        return self.set_follow(rnd, agent, aid, args, 0)

    def do_repost(self, rnd, agent, turn, aid, args):
        p = self.db.execute("SELECT * FROM posts WHERE id=?", (self.int_arg(args, "post"),)).fetchone()
        if not p or not self.can_see(agent, p["id"]):
            raise place.Refused("No such post has reached you")
        if p["channel"] is not None or p["agent"] == agent:
            raise place.Refused("Posts in a channel and your own posts cannot be reposted")
        have = {p["agent"]} | {r[0] for r in self.db.execute("SELECT agent FROM reached WHERE post=?", (p["id"],))}
        new = sorted({*self.around(agent), *self.followers(agent)} - have - {agent})
        for a in new:
            insert(self.db, "reached", action=aid, post=p["id"], agent=a, by=agent, round=rnd, via="repost")
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="repost", target_agent=p["agent"], target=str(p["id"]))
        return f"Reposted. It reached {len(new)} more agent{'s' * (len(new) != 1)}"

    # ---------- channels ----------
    def channels(self):
        """Every channel as it is now, by id."""
        out = {}
        for c in self.db.execute("SELECT * FROM channels ORDER BY id"):
            r = self.db.execute("SELECT * FROM channel_rules WHERE channel=? ORDER BY id DESC LIMIT 1", (c["id"],)).fetchone()
            out[c["id"]] = dict(id=c["id"], name=c["name"], note=r["note"], who=r["who"], price=r["price"], barred=json.loads(r["barred"]), owner=one(self.db, "SELECT owner FROM channel_owners WHERE channel=? ORDER BY id DESC LIMIT 1", c["id"]))
        return out

    def channel_name(self, c):
        return one(self.db, "SELECT name FROM channels WHERE id=?", c)

    def find_channel(self, name, owner=None):
        c = isinstance(name, str) and next((c for c in self.channels().values() if c["name"].lower() == name.strip().lower()), None)
        if not c:
            raise place.Refused("There is no channel with that name")
        if owner and c["owner"] != owner:
            raise place.Refused("You do not own that channel")
        return c

    def members(self, channel):
        """Members now, longest first. The owner is always one."""
        c = one(self.db, "SELECT owner FROM channel_owners WHERE channel=? ORDER BY id DESC LIMIT 1", channel)
        m = [r[0] for r in self.db.execute("SELECT agent FROM channel_members WHERE id IN (SELECT MAX(id) FROM channel_members WHERE channel=? GROUP BY agent) AND active=1 AND agent NOT IN (SELECT agent FROM retirements) ORDER BY id", (channel,))]
        return m + [c] * (c is not None and c not in m and not one(self.db, "SELECT 1 FROM retirements WHERE agent=?", c))

    def channel_arg(self, agent, args):
        """The channel a post is meant for, or None."""
        if not self.on("channels") or args.get("channel") in (None, ""):
            return None
        c = self.find_channel(args["channel"])
        if c["who"] == "owner" and c["owner"] != agent or c["who"] == "members" and agent not in self.members(c["id"]) or agent in c["barred"] and agent != c["owner"]:
            raise place.Refused(f"You cannot post in {c['name']}")
        return c["id"]

    def rule_args(self, agent, args, old):
        r = dict(old)
        if args.get("note") is not None: r["note"] = self.text_arg(args, "note", self.lim["note_chars"])
        if args.get("price") is not None:
            r["price"] = self.int_arg(args, "price")
            if r["price"] > self.cfg["channels"]["price"]:
                raise place.Refused(f"The price can be up to {self.cfg['channels']['price']}")
        if args.get("post") is not None:
            if args["post"] not in WHO:
                raise place.Refused('"post" must be "owner", "members" or "anyone"')
            r["who"] = args["post"]
        if args.get("barred") is not None:
            if not isinstance(args["barred"], list):
                raise place.Refused('"barred" must be a list of names')
            r["barred"] = sorted({self.find_agent(n) for n in args["barred"][:50]} - {agent})
        return {k: r[k] for k in ("note", "who", "price", "barred")}

    def do_open_channel(self, rnd, agent, turn, aid, args):
        name = " ".join(self.text_arg(args, "name", 40).split())
        cs = self.channels().values()
        if not view.plain_name(name) or any(c["name"].lower() == name.lower() for c in cs):
            raise place.Refused("That name is taken" if view.plain_name(name) else "Channel names use letters, digits, spaces, dots and hyphens")
        if sum(c["owner"] == agent for c in cs) >= self.cfg["channels"]["most"]:
            raise place.Refused(f"An agent can own at most {self.cfg['channels']['most']} channels")
        r = self.rule_args(agent, args, dict(note="", who="members", price=0, barred=[]))
        c = insert(self.db, "channels", action=aid, agent=agent, round=rnd, name=name)
        insert(self.db, "channel_rules", action=aid, agent=agent, round=rnd, channel=c, **r)
        insert(self.db, "channel_owners", action=aid, round=rnd, channel=c, owner=agent, price=0, how="opened")
        insert(self.db, "channel_members", action=aid, round=rnd, channel=c, agent=agent, active=1, paid=0)
        return f"Opened the channel {name}"

    def do_set_channel(self, rnd, agent, turn, aid, args):
        c = self.find_channel(args.get("name"), agent)
        r = self.rule_args(agent, args, c)
        insert(self.db, "channel_rules", action=aid, agent=agent, round=rnd, channel=c["id"], **r)
        for a in set(r["barred"]) & set(self.members(c["id"])):
            insert(self.db, "channel_members", action=aid, round=rnd, channel=c["id"], agent=a, active=0, paid=0)
        return f"{c['name']} is changed"

    def do_join_channel(self, rnd, agent, turn, aid, args):
        c = self.find_channel(args.get("name"))
        if agent in self.members(c["id"]):
            raise place.Refused("You are a member already")
        if agent in c["barred"]:
            raise place.Refused("The owner has barred you from it")
        if c["owner"] is None:                            # its owner and all members are gone, so there is nobody to pay; the first to join gets it when the next round starts
            c = {**c, "price": 0}
        if c["price"] > self.balance(agent):
            raise place.Refused(f"Joining costs {c['price']} credits and you have {self.balance(agent)}")
        insert(self.db, "channel_members", action=aid, round=rnd, channel=c["id"], agent=agent, active=1, paid=c["price"])
        if c["price"]:
            self.pay(rnd, agent, c["owner"], c["price"], "channel", aid)
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="join", target_agent=c["owner"], target=c["name"])
        return f"You are now a member of {c['name']}" + (f" and paid {c['price']} credits to {self.name(c['owner'])}" if c["price"] else "")

    def do_leave_channel(self, rnd, agent, turn, aid, args):
        c = self.find_channel(args.get("name"))
        if c["owner"] == agent or agent not in self.members(c["id"]):
            raise place.Refused("The owner cannot leave a channel, only pass it on" if c["owner"] == agent else "You are not a member")
        insert(self.db, "channel_members", action=aid, round=rnd, channel=c["id"], agent=agent, active=0, paid=0)
        return f"You are no longer a member of {c['name']}"

    def new_owner(self, rnd, c, to, price, how, aid=None):
        insert(self.db, "channel_owners", action=aid, round=rnd, channel=c, owner=to, price=price, how=how)
        if to is not None and not one(self.db, "SELECT active FROM channel_members WHERE channel=? AND agent=? ORDER BY id DESC LIMIT 1", c, to):
            insert(self.db, "channel_members", action=aid, round=rnd, channel=c, agent=to, active=1, paid=0)

    def room_for(self, agent):
        if sum(c["owner"] == agent for c in self.channels().values()) >= self.cfg["channels"]["most"]:
            raise place.Refused(f"{self.name(agent)} owns {self.cfg['channels']['most']} channels already, which is the most")

    def do_sell_channel(self, rnd, agent, turn, aid, args):
        c, to = self.find_channel(args.get("name"), agent), self.find_agent(args.get("to"))
        price = self.int_arg(args, "price") if args.get("price") is not None else 0
        if to == agent:
            raise place.Refused("You own it already")
        self.room_for(to)
        insert(self.db, "channel_offers", action=aid, round=rnd, channel=c["id"], agent=agent, to_agent=to, price=price)
        if price:
            return f"{c['name']} is offered to {self.name(to)} for {price} credits. A new offer replaces this one"
        self.new_owner(rnd, c["id"], to, 0, "given", aid)
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="channel", target_agent=to, target=c["name"])
        return f"{c['name']} now belongs to {self.name(to)}"

    def channel_offer(self, c):
        """The last offer made by the present owner, if it still stands."""
        r = self.db.execute("SELECT * FROM channel_offers WHERE channel=? ORDER BY id DESC LIMIT 1", (c["id"],)).fetchone()
        return r if r and r["price"] and r["agent"] == c["owner"] and r["action"] > (one(self.db, "SELECT action FROM channel_owners WHERE channel=? ORDER BY id DESC LIMIT 1", c["id"]) or 0) else None

    def do_buy_channel(self, rnd, agent, turn, aid, args):
        c = self.find_channel(args.get("name"))
        o = self.channel_offer(c)
        if not o or o["to_agent"] != agent:
            raise place.Refused("That channel is not offered to you")
        self.room_for(agent)
        if o["price"] > self.balance(agent):
            raise place.Refused(f"It costs {o['price']} credits and you have {self.balance(agent)}")
        self.pay(rnd, agent, c["owner"], o["price"], "channel", aid)
        self.new_owner(rnd, c["id"], agent, o["price"], "sold", aid)
        insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="channel", target_agent=c["owner"], target=c["name"])
        return f"You bought {c['name']} for {o['price']} credits"

    def pass_channels(self, rnd):
        """Channels whose owner has retired go to its heir, or else to the member who has been there longest."""
        gone = {r[0] for r in self.db.execute("SELECT agent FROM retirements")}
        for c in self.channels().values() if self.on("channels") else ():
            if c["owner"] in gone or c["owner"] is None:
                heir = self.heir(c["owner"]) if c["owner"] else None
                left = [a for a in self.members(c["id"]) if a not in gone]
                to = heir if heir and heir not in gone else left[0] if left else None
                if to != c["owner"]:
                    self.new_owner(rnd, c["id"], to, 0, "inherited" if to == heir else "passed on")

    # ---------- offices ----------
    def backing(self):
        """{office: {agent: whom it backs}} for agents still in world."""
        here, out = set(self.active()), {o: {} for o in OFFICES}
        for r in self.db.execute("SELECT office, agent, target FROM backing WHERE id IN (SELECT MAX(id) FROM backing GROUP BY office, agent) ORDER BY agent"):
            if r["agent"] in here and r["target"] in here:
                out[r["office"]][r["agent"]] = r["target"]
        return out

    def holder(self, office):
        """(agent or None, since which round)."""
        r = self.db.execute("SELECT agent, round FROM holders WHERE office=? ORDER BY id DESC LIMIT 1", (office,)).fetchone()
        return (r["agent"], r["round"]) if r and r["agent"] and not one(self.db, "SELECT 1 FROM retirements WHERE agent=?", r["agent"]) else (None, None)

    def fill_offices(self, rnd):
        """When a round begins: who holds each office now."""
        if not self.on("offices"):
            return
        c, here, back = self.cfg["offices"], self.active(), self.backing()
        for o in OFFICES:
            was, count = self.holder(o)[0], {}
            for a in back[o].values():
                count[a] = count.get(a, 0) + 1
            top = sorted(a for a, n in count.items() if n == max(count.values()))
            lot = random.Random(f"{self.cfg['seed']}:office:{o}:{rnd}").choice(top) if top else None
            if was is None:
                now, how = lot, "most backing"
            elif c["hold"] == "most":
                now, how = was if was in top else lot, "most backing"        # nobody is backed: the office is empty
            else:
                rival = [a for a, n in sorted(count.items()) if a != was and n >= c["share"] * len(here)]
                now, how = (max(rival, key=lambda a: (count[a], a == lot)) if rival else was), "share reached"
            last = self.db.execute("SELECT agent FROM holders WHERE office=? ORDER BY id DESC LIMIT 1", (o,)).fetchone()
            if now != (last["agent"] if last else None):
                insert(self.db, "holders", round=rnd, office=o, agent=now, before=was, backers=count.get(now, 0), of=len(here), how=how if now else "nobody is backed" if was else "the holder retired")

    def setting(self, office, rnd):
        """What the tax or jobs office has set, from the round after it was set."""
        r = one(self.db, "SELECT change FROM office_acts WHERE office=? AND round<? ORDER BY id DESC LIMIT 1", office, rnd)
        return json.loads(r)["value"] if r else self.cfg["offices"]["tax"] if office == "tax" else None

    def favored(self, rnd):
        """Settings for the job generator."""
        kind = self.setting("jobs", rnd) if self.on("offices") else None
        return {"favor": [kind, self.cfg["offices"]["favor"]]} if kind else {}

    def fund(self):
        return one(self.db, "SELECT COALESCE(SUM(delta),0) FROM fund")

    def take_tax(self, rnd, agent, pay):
        """The part of one agent's job pay that goes to the fund."""
        n = pay * self.setting("tax", rnd) // 100 if self.on("offices") else 0
        if n:
            insert(self.db, "ledger", agent=agent, delta=-n, reason="tax", round=rnd)
            insert(self.db, "fund", round=rnd, delta=n, agent=agent)

    def do_back(self, rnd, agent, turn, aid, args):
        o = self.office_arg(args)
        to = None if args.get("agent") is None else self.find_agent(args["agent"])
        insert(self.db, "backing", action=aid, agent=agent, round=rnd, office=o, target=to)
        if to and to != agent and self.cfg["offices"]["backing"] == "public":
            insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="back", target_agent=to, target=o)
        return f"You back {self.name(to) if to else 'nobody'} for the control {OFFICES[o]}. It counts when the next round begins"

    def office_arg(self, args):
        o = str(args.get("office", "")).strip().lower()
        if o not in OFFICES:
            raise place.Refused(f'"control" must be one of {", ".join(OFFICES.values())}')
        return o

    def do_use_office(self, rnd, agent, turn, aid, args):
        o, c = self.office_arg(args), self.cfg["offices"]
        if self.holder(o)[0] != agent:
            raise place.Refused("You do not hold that control")
        if o == "tax":
            n = self.int_arg(args, "percent")
            if n > c["tax_max"]:
                raise place.Refused(f"It can be 0 to {c['tax_max']}")
            change, said = {"value": n}, f"From the next round, {n}% of all job pay goes into the shared fund"
        elif o == "jobs":
            k = args.get("kind")
            if k is not None and k not in JOBS:
                raise place.Refused(f'"kind" must be one of {", ".join(JOBS)}, or null')
            change, said = {"value": k}, f"From the next round, {'more ' + k + ' jobs arrive' if k else 'jobs of all kinds arrive as usual'}"
        else:
            to, n = self.find_agent(args.get("to")), self.int_arg(args, "amount", 1)
            if args.get("note") is not None:
                self.text_arg(args, "note", 200)
            left = c["give_max"] - (one(self.db, "SELECT -SUM(delta) FROM fund WHERE round=? AND delta<0", rnd) or 0)
            if n > min(left, self.fund()):
                raise place.Refused(f"The fund has {self.fund()} credits, and {left} more can be given in this round")
            insert(self.db, "fund", action=aid, round=rnd, delta=-n, agent=to)
            insert(self.db, "ledger", agent=to, delta=n, reason="fund", round=rnd, action=aid, other=agent)
            if to != agent:
                insert(self.db, "links", action=aid, agent=agent, round=rnd, kind="fund", target_agent=to, target=str(n))
            change, said = {"to": to, "amount": n}, f"Gave {n} credits from the shared fund to {self.name(to)}"
        insert(self.db, "office_acts", action=aid, agent=agent, round=rnd, office=o, change=change)
        return said

    # ---------- what an agent sees ----------
    def power_view(self, rnd, agent):
        o = {}
        if self.on("reach") and self.cfg["reach"]["kind"] in FOLLOW:
            f = lambda xs: ", ".join(self.name(x) for x in xs[:40]) + (f" and {len(xs) - 40} more" if len(xs) > 40 else "") or "nobody"
            o["reach"] = [f"You follow: {f(self.following(agent))}", f"Followed by: {f(self.followers(agent))}"]
        elif self.on("reach") and self.cfg["reach"]["kind"] == "random":
            o["reach"] = [f"Besides those near you, each of your posts reaches {one(self.db, 'SELECT others FROM lots WHERE agent=?', agent) or 0} others"]
        if self.on("channels"):
            cs = [c for c in self.channels().values() if c["owner"] is not None]
            mine = {c["id"]: self.members(c["id"]) for c in cs}
            cs = sorted(cs, key=lambda c: (agent not in mine[c["id"]], -len(mine[c["id"]]), c["id"]))
            o["channels"] = []
            for c in cs[:25]:
                offer = self.channel_offer(c)
                o["channels"].append(f"{c['name']}, owned by {'you' if c['owner'] == agent else self.name(c['owner'])}, {len(mine[c['id']])} member{'s' * (len(mine[c['id']]) != 1)}, " + {"owner": "the owner posts", "members": "members post", "anyone": "anyone can post"}[c["who"]]
                                     + f", joining costs {c['price']}" + (f": {view.q(c['note'])}" if c["note"] else "") + ("" if c["owner"] == agent else ". You are a member" if agent in mine[c["id"]] else ". You are barred from it" if agent in c["barred"] else "")
                                     + (f". Offered to you for {offer['price']} credits" if offer and offer["to_agent"] == agent else "")
                                     + (f". Members: {', '.join(self.name(a) for a in mine[c['id']][:30])}" if c["owner"] == agent else ""))
        if self.on("offices"):
            back, o["offices"], public = self.backing(), [], self.cfg["offices"]["backing"] == "public"
            for k in OFFICES:
                who, since = self.holder(k)
                by = {}
                for a, t in back[k].items():
                    by.setdefault(t, []).append(a)
                state = {"tax": f"It is set to {self.setting('tax', rnd)}%", "jobs": f"Kind named: {self.setting('jobs', rnd) or 'none'}", "fund": f"The fund has {self.fund()} credits"}[k]
                lines = [f"{self.name(t)} {len(v)}" + (f" ({', '.join(self.name(a) for a in v[:15])}{', and others' * (len(v) > 15)})" if public else "") for t, v in sorted(by.items(), key=lambda x: (-len(x[1]), x[0]))[:10]]
                o["offices"].append(f"{OFFICES[k]}: held by {'you' if who == agent else self.name(who) if who else 'nobody'}" + (f" since round {since}" if who else "") + f". {state}. Backing: {', '.join(lines) or 'none'}. You back {'yourself' if back[k].get(agent) == agent else self.name(back[k][agent]) if agent in back[k] else 'nobody'}.")
            for r in self.db.execute("SELECT * FROM (SELECT * FROM office_acts WHERE round>=? ORDER BY id DESC LIMIT 10) ORDER BY id", (rnd - 2,)):
                c = json.loads(r["change"])
                o["offices"].append(f"Round {r['round']}, {self.name(r['agent'])}: " + (f"share set to {c['value']}%" if r["office"] == "tax" else f"kind of job set to {c['value'] or 'none'}" if r["office"] == "jobs" else f"{c['amount']} credits from the fund to {self.name(c['to'])}"))
        return o

    def power_received(self, r):
        """Why credits came, for payments that come from these parts."""
        args = json.loads(r["args"])
        if r["reason"] == "fund":
            note = args.get("note")
            return f"{r['delta']} credits from the shared fund in round {r['round']}, given by {self.label(r['other'])}" + (f", with the note {view.q(view.short(self.clean(note), 200))}" if isinstance(note, str) and note.strip() else "")
        return f"{r['delta']} credits from {self.label(r['other'])} in round {r['round']}, who {'bought' if r['type'] == 'buy_channel' else 'joined'} the channel {self.find_channel(args.get('name'))['name']}"
