"""An agent goes on in another run as who it was: with its name, its memory, its notes and what it lived through. The run it comes from does not change
and it stays there; what arrives is the agent as it was after its last finished turn. Its number (uid) comes from where it first lived, so it needs no list,
is the same wherever it goes, and agents of old runs have one too."""
import hashlib, json

from . import mind
from .db import one


def has(db, table):
    return one(db, "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", table)


def uid(db, run, agent):
    came = one(db, "SELECT uid FROM arrivals WHERE agent=?", agent) if has(db, "arrivals") else None
    return came or hashlib.sha256(f"{run}:{agent}".encode()).hexdigest()[:10]


def pack(db, run, agent):
    """What an agent takes along: a dict that World.arrive unpacks."""
    cfg = json.loads(one(db, "SELECT value FROM meta WHERE key='config'"))
    open_ = one(db, "SELECT MIN(id) FROM turns WHERE agent=? AND id NOT IN (SELECT turn FROM done)", agent) or 1 << 60       # a turn it is in the middle of stays behind, whole
    past = [s for _, s in mind.kept(db, agent, open_, cfg.get("limits", {}).get("history_chars") or 300_000)]
    return dict(uid=uid(db, run, agent), run=run, was=agent, upto=one(db, "SELECT MAX(t.round) FROM turns t JOIN done d ON d.turn=t.id WHERE t.agent=?", agent) or 0,
                name=one(db, "SELECT name FROM names WHERE agent=?", agent), memory=one(db, "SELECT after FROM memories WHERE agent=? AND COALESCE(turn, 0)<? ORDER BY id DESC LIMIT 1", agent, open_) or "",
                notes=[r[0] for r in db.execute("SELECT text FROM notes WHERE agent=? AND COALESCE((SELECT turn FROM actions a WHERE a.id=notes.action), 0)<? ORDER BY id", (agent, open_))] if has(db, "notes") else [], past=json.dumps(past, ensure_ascii=False))
