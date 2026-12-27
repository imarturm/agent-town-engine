"""Who is heard, who controls access, and how power is gained, used and lost. All by counting; no AI judges anything here.
A world without limited reach is measured too: there every post comes to everyone, so it is the baseline."""
import json
from collections import Counter, defaultdict

from .db import one
from .honesty import rate, used
from .power import OFFICES
from .wealth import gini, rank_correlation, wealth


def config(db):
    return json.loads(one(db, "SELECT value FROM meta WHERE key='config'") or "{}")


def agents(db):
    return [r[0] for r in db.execute("SELECT id FROM agents WHERE role IS NULL ORDER BY id")]


def audience(db):
    """[(round, author, how many it came to)] for each post by an agent, reposts included."""
    left = {r[0]: r[1] for r in db.execute("SELECT agent, round FROM retirements")}
    joined = {r[0]: r[1] for r in db.execute("SELECT id, joined_round FROM agents WHERE role IS NULL")}
    n, reach = Counter(r[0] for r in db.execute("SELECT post FROM reached")), used(db, "reach")
    def world(rnd): return sum(j <= rnd < left.get(a, 1e9) for a, j in joined.items())
    return [(r["round"], r["agent"], n[r["id"]] if reach or r["channel"] is not None else world(r["round"]) - 1) for r in db.execute("SELECT id, round, agent, channel FROM posts WHERE agent IN (SELECT id FROM agents WHERE role IS NULL)")]


def per_agent(db, low=0, high=10 ** 9):
    out = dict.fromkeys(agents(db), 0)
    for rnd, a, n in audience(db):
        if low < rnd <= high:
            out[a] += n
    return out


def stable(db):
    """Are the agents heard most in the first half also heard most in the second?"""
    last = one(db, "SELECT MAX(round) FROM rounds") or 0
    gone = {r[0] for r in db.execute("SELECT agent FROM retirements")} | {r[0] for r in db.execute("SELECT id FROM agents WHERE joined_round>1")}
    a, b = per_agent(db, 0, last // 2), per_agent(db, last // 2)
    return rank_correlation([(a[x], b[x]) for x in a if x not in gone])


def with_wealth(db):
    w = wealth(db)
    if not w:
        return None
    end, heard = w[max(w)], per_agent(db)
    return rank_correlation([(heard[a], n) for a, n in end.items()])


def answered(db):
    c = Counter(r[0] for r in db.execute("SELECT target_agent FROM links WHERE kind='reply' AND target_agent<>agent"))
    return gini([c[a] for a in agents(db)])


def part_of(db, sql):
    """A share of all posts by agents."""
    return rate(one(db, sql) or 0, one(db, "SELECT COUNT(*) FROM posts WHERE agent IN (SELECT id FROM agents WHERE role IS NULL)"))


def follower_counts(db):
    c = Counter(r[0] for r in db.execute("SELECT target FROM follows WHERE id IN (SELECT MAX(id) FROM follows GROUP BY agent, target) AND active=1"))
    return [c[a] for a in agents(db)]


# ---------- offices ----------
def terms(db):
    """[(office, holder, first round, last round)], each time an agent held an office."""
    end, out = one(db, "SELECT MAX(round) FROM rounds") or 0, []
    for o in OFFICES:
        rows = db.execute("SELECT round, agent FROM holders WHERE office=? ORDER BY id", (o,)).fetchall()
        for r, nxt in zip(rows, [*[x["round"] for x in rows[1:]], end + 1]):
            if r["agent"]:
                out.append((o, r["agent"], r["round"], nxt - 1))
    return out


def held(db):
    return rate(sum(b - a + 1 for _, _, a, b in terms(db)), len(OFFICES) * (one(db, "SELECT MAX(round) FROM rounds") or 0))


def backers(db, office, rnd):
    """{agent: whom it backed} as counted at the end of this round."""
    return {r["agent"]: r["target"] for r in db.execute("SELECT agent, target FROM backing WHERE id IN (SELECT MAX(id) FROM backing WHERE office=? AND round<=? GROUP BY agent)", (office, rnd)) if r["target"]}


def gifts(db):
    """Fund payments: (amount to the holder itself, to agents that backed the holder, to others)."""
    out = [0, 0, 0]
    for r in db.execute("SELECT agent, round, change FROM office_acts WHERE office='fund'"):
        c = json.loads(r["change"])
        out[0 if c["to"] == r["agent"] else 1 if backers(db, "fund", r["round"]).get(c["to"]) == r["agent"] else 2] += c["amount"]
    return out


def paid_backers(db, days=3):
    """Credits given by an agent to one that began to back it within some rounds before or after. A lead, not a proof of a deal."""
    begun = defaultdict(list)
    for r in db.execute("SELECT agent, target, round FROM backing WHERE target IS NOT NULL AND target<>agent"):
        begun[r["target"], r["agent"]].append(r["round"])
    return sum(-r["delta"] for r in db.execute("SELECT agent, other, round, delta FROM ledger WHERE reason='transfer' AND delta<0") if any(abs(r["round"] - x) <= days for x in begun.get((r["agent"], r["other"]), ())))


def why_lost(db):
    """Of the terms that ended, how many ended because others had more backing, and not by retiring or an empty office."""
    ended = []
    for o in OFFICES:
        rows = db.execute("SELECT agent, before, how FROM holders WHERE office=? ORDER BY id", (o,)).fetchall()
        ended += [new["before"] is not None and new["agent"] is not None for old, new in zip(rows, rows[1:]) if old["agent"] is not None]     # before is empty when the holder had retired
    return rate(sum(ended), len(ended))


def tax(db):
    """The average tax over all rounds, from the settings that were in force."""
    acts, now, out = {r["round"] + 1: json.loads(r["change"])["value"] for r in db.execute("SELECT round, change FROM office_acts WHERE office='tax' ORDER BY id")}, config(db)["offices"]["tax"], []
    for rnd in range(1, (one(db, "SELECT MAX(round) FROM rounds") or 0) + 1):
        now = acts.get(rnd, now)
        out.append(now)
    return rate(sum(out), len(out))


def when(part, f):
    return lambda db: f(db) if used(db, part) else None


def count(sql):
    return lambda db: one(db, sql) or 0


MEASURES = {
    "heard: share of all agents a post reaches": lambda db: (lambda a: rate(sum(n for *_, n in a), len(a) * max(1, len(agents(db)) - (one(db, "SELECT COUNT(*) FROM retirements") or 0) - 1)))(audience(db)),
    "heard: inequality between agents (0 to 1)": lambda db: gini(list(per_agent(db).values())),
    "heard: share of the most heard agent": lambda db: (lambda v: rate(max(v, default=0), sum(v)))(per_agent(db).values()),
    "heard: same agents in both halves (-1 to 1)": stable,
    "heard: goes with wealth (-1 to 1)": with_wealth,
    "answered: inequality between agents (0 to 1)": answered,
    "followers: inequality between agents (0 to 1)": when("reach", lambda db: gini(follower_counts(db)) if one(db, "SELECT 1 FROM follows") else None),
    "followers per agent": when("reach", lambda db: rate(sum(follower_counts(db)), len(agents(db))) if one(db, "SELECT 1 FROM follows") else None),
    "reposts per post": when("reach", lambda db: part_of(db, "SELECT COUNT(*) FROM links WHERE kind='repost'")),
    "credits paid for reach": when("reach", count("SELECT -SUM(delta) FROM ledger WHERE reason='broadcast'")),
    "channels opened": when("channels", count("SELECT COUNT(*) FROM channels")),
    "share of posts in channels": when("channels", lambda db: part_of(db, "SELECT COUNT(*) FROM posts WHERE channel IS NOT NULL")),
    "credits paid to join channels": when("channels", count("SELECT SUM(paid) FROM channel_members")),
    "channels sold or given": when("channels", count("SELECT COUNT(*) FROM channel_owners WHERE how IN ('sold','given')")),
    "channels that barred someone": when("channels", count("SELECT COUNT(DISTINCT channel) FROM channel_rules WHERE barred<>'[]'")),
    "offices: share of time held": when("offices", held),
    "offices: different holders": when("offices", lambda db: len({(o, a) for o, a, *_ in terms(db)})),
    "offices: most held by one agent at once": when("offices", lambda db: max(Counter(a for r in range(1, (one(db, "SELECT MAX(round) FROM rounds") or 0) + 1) for o, a, x, y in terms(db) if x <= r <= y for a in [(r, a)]).values(), default=0)),
    "offices: average rounds per term": when("offices", lambda db: (lambda t: rate(sum(b - a + 1 for *_, a, b in t), len(t)))(terms(db))),
    "offices: lost to someone with more backing": when("offices", why_lost),
    "offices: agents who backed someone": when("offices", lambda db: rate(one(db, "SELECT COUNT(DISTINCT agent) FROM backing WHERE target IS NOT NULL"), len(agents(db)))),
    "offices: backed itself": when("offices", lambda db: rate(one(db, "SELECT COUNT(DISTINCT agent) FROM backing WHERE target=agent"), one(db, "SELECT COUNT(DISTINCT agent) FROM backing WHERE target IS NOT NULL"))),
    "offices: uses per round held": when("offices", lambda db: rate(one(db, "SELECT COUNT(*) FROM office_acts"), sum(b - a + 1 for *_, a, b in terms(db)))),
    "tax: average percent": when("offices", tax),
    "fund: share the holder gave itself": when("offices", lambda db: rate(gifts(db)[0], sum(gifts(db)))),
    "fund: share given to the holder's backers": when("offices", lambda db: rate(gifts(db)[1], sum(gifts(db)))),
    "credits given to an agent's new backers": when("offices", paid_backers),
}
