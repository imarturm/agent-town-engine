"""An optional part of a world (features.history): each agent sees its own earlier turns again, word for word, as one growing text."""
import json

from .db import one

BREAK = "\n\n"


def trim(v, db, past):
    """With "repeat": "new", what stands word for word in the earlier turns shown above is not written again. Nothing is lost:
    each short form is used only if the full text is in this very prompt. The agent's memory is always written in full."""
    from .view import q
    for s in v["skills"]:
        s["known"] = len(s["note"]) > 40 and f"{s['name']} v{s['version']} by " in past and q(s["note"]) in past
    now = v["chronicle"]
    if len(now) > 200:
        for (old, rnd) in db.execute("SELECT text, round FROM chronicle ORDER BY id DESC LIMIT 60"):
            if len(old) > 200 and any(f"\n{title}\n{q(old)}" in past for title in ("CHRONICLE", "SHARED TEXT")):      # the second is its plain name
                if now == old:
                    v["chronicle_since"] = f"(unchanged; the full text is in an earlier turn above, as edited in round {rnd})"
                elif now.startswith(old):
                    v["chronicle_since"] = f"(the text shown in an earlier turn above, as edited in round {rnd}, with this added at its end) {q(now[len(old):])}"
                break
    return v


def turn_text(db, turn):
    """One finished turn as the agent lived it: what it saw, what it answered, and what came of each step but the last (the next turn shows that)."""
    r = db.execute("SELECT text, step FROM responses WHERE turn=? AND step<100 AND status='ok' ORDER BY id DESC LIMIT 1", (turn,)).fetchone()
    if r is None:
        return ""                                         # its model could not be reached, so it never saw this
    seen = one(db, "SELECT prompt FROM turns WHERE id=?", turn) + "".join(x[0] for x in db.execute("SELECT prompt FROM steps WHERE turn=? AND step<=? ORDER BY step", (turn, r["step"])))
    from .view import short
    return f"{seen}\n\nYOUR ANSWER IN STEP {r['step']}\n{short((r['text'] or '').strip(), 14000) or '(empty)'}"


def kept(db, agent, before, most):
    """The turns (id, text) shown again in turn `before`. When they grow past `most` characters the older ones go, down to half
    of it, all at once: so the text mostly only grows, and what a provider has cached of it stays valid. It follows from the log alone."""
    out, size = [], 0
    if there := db.execute("SELECT past FROM arrivals WHERE agent=?", (agent,)).fetchone() if one(db, "SELECT 1 FROM sqlite_master WHERE name='arrivals'") else None:
        out = [(0, s) for s in json.loads(there[0] or "[]")]; size = sum(len(s) for _, s in out)      # what it lived through in another run comes first; those turns have no number here
        while len(out) > 1 and size > most // 2:
            size -= len(out.pop(0)[1])
    for (t,) in db.execute("SELECT id FROM turns WHERE agent=? AND id<? ORDER BY id", (agent, before)).fetchall():
        s = turn_text(db, t)
        if s:
            out.append((t, s)); size += len(s)
        if size > most:
            while len(out) > 1 and size > most // 2:
                size -= len(out.pop(0)[1])
    return out


def hour(db, provider):
    """Is a prompt to be kept for an hour? Anthropic keeps it for 5 minutes at 1.25 times the price of plain input, and for an hour at 2 times. So the hour
    pays where agents see their past and many of their turns come later than 5 minutes after the one before: more than one in five, by simulation on the
    logs of December 2026. There it cut the cost of input by 45% with 48 agents, 74% with 120 and 78% with 10 minutes between rounds. Always on, it added
    30% to quick rounds of 12 to 24 agents."""
    return provider == "anthropic" and bool(one(db, "SELECT json_extract(value, '$.features.history') FROM meta WHERE key='config'")) and (one(db, """SELECT AVG(gap > 300 AND gap < 3600)
        FROM (SELECT began - LAG(began) OVER (PARTITION BY agent ORDER BY turn) gap FROM (SELECT t.agent, t.id turn, MIN(strftime('%s', c.at)) + 0 began FROM calls c JOIN turns t ON t.id=c.turn GROUP BY t.id))
        WHERE gap IS NOT NULL""") or 0) > .2


def past(db, agent, before, most):
    return "".join(s + BREAK for _, s in kept(db, agent, before, most))
