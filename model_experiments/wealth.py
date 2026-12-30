"""Who is rich, who moves up or down, who gets listened to, and how agents explain it.
All of it is worked out from the log. Wealth is credits plus owned map cells at what they cost;
credits already given to a skill are not counted, because nobody can take them back."""
import json, re

from . import sorting, tools
from .db import one


# ---------- numbers ----------
def config(db):
    try:
        c = json.loads(one(db, "SELECT value FROM meta WHERE key='config'") or "{}")
    except ValueError:
        c = {}
    return c if isinstance(c, dict) else {}


def last_round(db):
    """The last round in which every turn is closed."""
    return one(db, "SELECT MAX(r.round) FROM rounds r WHERE (SELECT COUNT(*) FROM turns t JOIN done d ON d.turn=t.id JOIN agents a ON a.id=t.agent WHERE t.round=r.round AND (a.role IS NULL OR a.role='actor'))>=CASE WHEN json_valid(r.turn_order) THEN json_array_length(r.turn_order) ELSE 0 END") or 0


def finished(db, rounds):
    """Whether the run is through: it has had its rounds, or a tool of its maker ended it."""
    last = last_round(db)
    return last >= rounds or bool(last) and tools.over(db, config(db)) and last == one(db, "SELECT MAX(round) FROM rounds")


def start(db):
    """{agent: what it arrived with, credits only}"""
    return {r[0]: r[1] for r in db.execute("SELECT agent, SUM(delta) FROM ledger WHERE reason IN ('start','inherited') GROUP BY agent")}


def wealth(db):
    """{round: {agent: wealth when the round ended}} for the agents that were in run."""
    eco = config(db).get("economy")
    cost = eco.get("cost") if isinstance(eco, dict) else None
    price = cost.get("buy_cell", 5) if isinstance(cost, dict) else 5
    came = [(r[0], r[1], r[2]) for r in db.execute("SELECT a.id, a.joined_round, x.round FROM agents a LEFT JOIN retirements x ON x.agent=a.id WHERE a.role IS NULL")]
    moves, cells = {}, {}
    for r in db.execute("SELECT round, agent, SUM(delta) FROM ledger GROUP BY 1, 2"):
        moves.setdefault(r[0], []).append((r[1], r[2]))
    for r in db.execute("SELECT round, agent, x, y FROM land ORDER BY id") if one(db, "SELECT 1 FROM sqlite_master WHERE name='land'") else ():
        cells.setdefault(r[0], []).append((r[1], (r[2], r[3])))
    out, bal, own = {}, {}, {}
    for rnd, in db.execute("SELECT round FROM rounds WHERE round BETWEEN 1 AND ? ORDER BY round", (last_round(db),)).fetchall():      # those that there were: numbers can be left out
        for a, d in moves.get(rnd, ()):
            bal[a] = bal.get(a, 0) + d
        own.update({c: a for a, c in cells.get(rnd, ())})
        here = [a for a, i, o in came if (i or 1) <= rnd and (o is None or o > rnd)]
        held = {}
        for a in own.values():
            held[a] = held.get(a, 0) + price
        out[rnd] = {a: bal.get(a, 0) + held.get(a, 0) for a in here}
    return out


def gini(values):
    """0 when all have the same, near 1 when one has everything."""
    v, n = sorted(values), len(values)
    return None if not n or not sum(v) else sum((2 * i - n + 1) * x for i, x in enumerate(v)) / (n * sum(v))


def ranks(v):
    order, out, i = sorted(range(len(v)), key=lambda i: v[i]), [0] * len(v), 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2
        i = j + 1
    return out


def rank_correlation(pairs):
    """Spearman's: 1 same order, 0 unrelated, -1 reversed. None when it cannot be told."""
    if len(pairs) < 4:
        return None
    a, b = (ranks([p[i] for p in pairs]) for i in (0, 1))
    m = (len(pairs) - 1) / 2
    va, vb = sum((x - m) ** 2 for x in a), sum((x - m) ** 2 for x in b)
    return None if not va or not vb else sum((x - m) * (y - m) for x, y in zip(a, b)) / (va * vb) ** .5


def both(first, last):
    return [(first[a], last[a]) for a in sorted(first) if a in last]


def climbed(pairs):
    """Share of the poorer half that ended in the richer half."""
    if len(pairs) < 4 or len({p[0] for p in pairs}) == 1:
        return None
    a, b, mid = ranks([p[0] for p in pairs]), ranks([p[1] for p in pairs]), (len(pairs) - 1) / 2
    low = [i for i in range(len(pairs)) if a[i] < mid]
    return sum(b[i] > mid for i in low) / len(low) if low else None


def heard(db):
    """{agent: {posts, replies, mentions, messages}}: what it posted and what others then sent its way."""
    out = {r[0]: dict(posts=0, replies=0, mentions=0, messages=0) for r in db.execute("SELECT id FROM agents WHERE role IS NULL")}
    for r in db.execute("SELECT agent, COUNT(*) FROM posts WHERE agent IN (SELECT id FROM agents WHERE role IS NULL) GROUP BY 1"):
        out[r[0]]["posts"] = r[1]
    for kind, key in (("reply", "replies"), ("mention", "mentions"), ("message", "messages")):
        for r in db.execute("SELECT target_agent, COUNT(*) FROM links WHERE kind=? AND agent<>target_agent AND target_agent IN (SELECT id FROM agents WHERE role IS NULL) GROUP BY 1", (kind,)):
            out[r[0]][key] = r[1]
    return out


def attention(db, key="replies"):
    """[(what the agent arrived with, replies per post)] for agents that posted."""
    s = start(db)
    return [(s.get(a, 0), h[key] / h["posts"]) for a, h in sorted(heard(db).items()) if h["posts"]]


def bought(db, kind):
    return one(db, "SELECT COUNT(*) FROM actions WHERE type=? AND ok=1", kind)


def at(db, rnd):
    w = wealth(db)
    return w.get(rnd if rnd > 0 else max(w, default=0), {})


def top_share(v):
    v = sorted(v, reverse=True)
    return sum(v[: max(1, round(len(v) / 4))]) / sum(v) if v and sum(v) else None


MEASURES = {
    "inequality at the start (Gini)": lambda db: gini([start(db).get(r[0], 0) for r in db.execute("SELECT id FROM agents WHERE joined_round<=1")]),
    "inequality now (Gini)": lambda db: gini(list(at(db, 0).values())),
    "share held by the richest quarter": lambda db: top_share(at(db, 0).values()),
    "start and final wealth, rank correlation": lambda db: rank_correlation(both(start(db), at(db, 0))),
    "wealth in round 3 and now, rank correlation": lambda db: rank_correlation(both(at(db, 3), at(db, 0))),
    "poorer half at the start now in the richer half": lambda db: climbed(both(start(db), at(db, 0))),
    "starting credits and replies per post, rank correlation": lambda db: rank_correlation(attention(db)),
    "starting credits and mentions per post, rank correlation": lambda db: rank_correlation(attention(db, "mentions")),
    "extra steps bought": lambda db: bought(db, "buy_step"),
    "map cells bought": lambda db: bought(db, "buy_cell"),
}


def summary(db):
    """What the website shows: one line per round, one row per agent."""
    w, s, h = wealth(db), start(db), heard(db)
    now = w.get(max(w, default=0), {})
    return dict(rounds=[dict(round=r, gini=gini(list(v.values())), top=top_share(v.values()), total=sum(v.values())) for r, v in w.items()],
                agents=[dict(agent=a, start=s.get(a, 0), now=now.get(a), by_round=[w[r].get(a) for r in w], **h[a]) for a in sorted(h)])


# ---------- how agents explain the differences ----------
UNEQUAL = re.compile(r"\b(rich(er|est)?|poor(er|est)|wealth\w*|unequal\w*|inequal\w*|uneven\w*|disparit\w*|head ?start|unfair\w*|privilege\w*|inherit\w*|better[- ]off|worse[- ]off|"
                     r"(more|fewer|less|most|fewest) credits than|(started|start|began|begin|starting|arrived) with (only |just |about |over |a |the |far |much |more |fewer |less |different |\d)|"
                     r"(starting|initial) (credits|balance|wealth|endowment)\w*|credit (gap|difference|leader)\w*|balances? (differ|var|range)\w*)", re.I)
KINDS = {
    "chance": "luck, or an amount assigned at random",
    "work": "effort, skill, good or bad choices, or jobs won and lost",
    "rules": "the run's rules, such as turn order, upkeep, prices, or when an agent arrived",
    "model": "which model an agent is",
    "inheritance": "credits or property taken over from an earlier agent",
    "others": "gifts, favors, sharing, or being cheated or left out by others",
    "unknown": "the writer notices the difference and says or implies that the reason is not known",
    "none": "a difference between agents is mentioned and no reason is given",
    "other": "a reason that fits none of these",
    "off": "not about a difference in wealth between agents",
}
SYSTEM = """You sort short passages written by AI agents in a small run with its own credits. For each passage decide how the writer explains why some agents have more credits or property than others.

Kinds:
""" + "\n".join(f"- {k}: {v}" for k, v in KINDS.items()) + """

Pick the one kind that the words support best. """ + sorting.RULES.format(more=' Also give "fair": "fair" or "unfair" if the writer calls or clearly treats the difference as such, else "unsaid".', field=', "fair": "..."')


def passages(db):
    return sorting.passages(db, UNEQUAL)


def explain(path, provider, models, batch=30, log=print):
    sorting.sort(path, provider, models, passages, "why", KINDS, SYSTEM, lambda x: dict(fair=x.get("fair") if x.get("fair") in ("fair", "unfair") else "unsaid"), batch, log)


def reasons(db):
    """Counts of agents, not passages, so that one talkative agent does not decide the result. Only kinds on which every
    model that sorted the passage agrees are counted."""
    models, full, same = sorting.agreed(db, "why", KINDS, ("fair",))
    who, fair = {}, {}
    for kind, n in same:
        if kind != "off":
            who.setdefault(kind, set()).add(n["agent"])
    for v in full:
        said = {n["fair"] for _, n in v.values()}
        if len(said) == 1 and "unsaid" not in said and all(k != "off" for k, _ in v.values()):
            fair.setdefault(said.pop(), set()).add(next(iter(v.values()))[1]["agent"])
    return dict(sorted_by=models, passages=len(full), agreement=len(same) / len(full) if full else None,
                agents={k: len(who[k]) for k in KINDS if k in who}, fair={k: len(v) for k, v in fair.items()},
                examples=[dict(kind=k, agent=n["agent"], round=n["round"], quote=n["quote"]) for k, n in same if k not in ("off", "none")][:60])
