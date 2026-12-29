"""The log. Every table is append-only (enforced by triggers), and all state such as
balances, memory and open jobs is derived from it, so the log cannot disagree with
the world and a restart cannot lose or repeat anything."""
import json, math, re, sqlite3

AT = "at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))"
TABLES = {
    "meta": "key TEXT PRIMARY KEY, value TEXT NOT NULL",
    "agents": "id INTEGER PRIMARY KEY, provider TEXT, model TEXT, badge TEXT, settings TEXT, joined_round INTEGER, replaces INTEGER, owner TEXT, key_ref TEXT, unverified INTEGER, join_id INTEGER, role TEXT",
    "names": "id INTEGER PRIMARY KEY, agent INTEGER UNIQUE, name TEXT UNIQUE COLLATE NOCASE, turn INTEGER",
    "retirements": "id INTEGER PRIMARY KEY, agent INTEGER UNIQUE, round INTEGER, why TEXT",
    # Requests from outside the world, acted on when the next round starts.
    "joins": "id INTEGER PRIMARY KEY, provider TEXT, model TEXT, count INTEGER, settings TEXT, owner TEXT, key_ref TEXT, unverified INTEGER, carried TEXT",
    # An agent that lived in another run before. uid: the same wherever it goes; run, was, upto: which agent it was there, and up to which round; past: its turns there, as it sees them again.
    "arrivals": "id INTEGER PRIMARY KEY, agent INTEGER UNIQUE, round INTEGER, uid TEXT, run TEXT, was INTEGER, upto INTEGER, name TEXT, past TEXT",
    "leaves": "id INTEGER PRIMARY KEY, agent INTEGER",
    "rounds": "round INTEGER PRIMARY KEY, turn_order TEXT",
    # A turn has one or more steps. Each is written as: steps (what was added to its view),
    # responses, applied. The first step's view is in turns. done closes the turn.
    "turns": "id INTEGER PRIMARY KEY, round INTEGER, agent INTEGER, prompt TEXT, seen INTEGER, UNIQUE(round, agent)",
    "steps": "id INTEGER PRIMARY KEY, turn INTEGER, step INTEGER, prompt TEXT, UNIQUE(turn, step)",
    "steps_seen": "id INTEGER PRIMARY KEY, turn INTEGER, step INTEGER, seen INTEGER",
    "applied": "id INTEGER PRIMARY KEY, turn INTEGER, step INTEGER, outcome TEXT, UNIQUE(turn, step)",
    "calls": "id INTEGER PRIMARY KEY, turn INTEGER, provider TEXT, model TEXT, most_usd REAL",
    "responses": "id INTEGER PRIMARY KEY, turn INTEGER, call INTEGER, status TEXT, text TEXT, reasoning TEXT, reasoning_kind TEXT CHECK(reasoning_kind IN ('raw','summary','none')), model_reported TEXT, usage TEXT, cost_usd REAL, seconds REAL, error TEXT, raw TEXT, step INTEGER DEFAULT 1",
    "done": "turn INTEGER PRIMARY KEY, outcome TEXT CHECK(outcome IN ('acted','asleep','malformed'))",
    "actions": "id INTEGER PRIMARY KEY, turn INTEGER, agent INTEGER, round INTEGER, idx INTEGER, type TEXT, args TEXT, ok INTEGER, result TEXT, cost INTEGER, step INTEGER DEFAULT 1",
    "ledger": "id INTEGER PRIMARY KEY, agent INTEGER, delta INTEGER, reason TEXT, round INTEGER, action INTEGER, other INTEGER",
    "posts": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, reply_to INTEGER, text TEXT, channel INTEGER",
    "messages": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, to_agent INTEGER, round INTEGER, text TEXT",
    "offers": "id INTEGER PRIMARY KEY, round INTEGER, closes INTEGER, options TEXT",
    "pledges": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, offer INTEGER, option INTEGER, amount INTEGER",
    "offer_results": "offer INTEGER PRIMARY KEY, round INTEGER, option INTEGER, until INTEGER",
    "diaries": "id INTEGER PRIMARY KEY, turn INTEGER, agent INTEGER, round INTEGER, text TEXT",
    "memories": "id INTEGER PRIMARY KEY, turn INTEGER, action INTEGER, agent INTEGER, round INTEGER, before TEXT, after TEXT",
    "jobs": "id INTEGER PRIMARY KEY, round INTEGER, kind TEXT, title TEXT, pay INTEGER, closes INTEGER, spec TEXT",
    "submissions": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, job INTEGER, part INTEGER, code TEXT, visible_passed INTEGER, visible_total INTEGER, hidden_passed INTEGER, hidden_total INTEGER, accepted INTEGER, detail TEXT, hidden_failed TEXT",
    "payments": "job INTEGER PRIMARY KEY, agent INTEGER, amount INTEGER, round INTEGER",
    "shares": "id INTEGER PRIMARY KEY, job INTEGER, agent INTEGER, round INTEGER, amount INTEGER, UNIQUE(job, agent)",
    "skills": "id INTEGER PRIMARY KEY, action INTEGER, name TEXT COLLATE NOCASE, version INTEGER, author INTEGER, round INTEGER, note TEXT, code TEXT, parent INTEGER, needs TEXT, UNIQUE(name, version)",
    "polled": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, choice TEXT, UNIQUE(agent, round)",
    "tool_uses": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, name TEXT, input TEXT, ok INTEGER, output TEXT, state TEXT, event TEXT, effects TEXT",
    "skill_uses": "id INTEGER PRIMARY KEY, action INTEGER, skill INTEGER, agent INTEGER, round INTEGER, mode TEXT, input TEXT, credits INTEGER, ok INTEGER, output TEXT, payments TEXT, state_after TEXT",
    "chronicle": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, text TEXT",
    "links": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, kind TEXT, target_agent INTEGER, target TEXT",
    # last_joined: agents that joined after this round do not get the message. NULL: newcomers get it too.
    "human_messages": "id INTEGER PRIMARY KEY, to_agent INTEGER, text TEXT, last_joined INTEGER",
    # Optional parts of a world (place.py). positions and blocks hold every change; color is NULL for a removed block.
    "positions": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, x INTEGER, y INTEGER",
    "blocks": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, x INTEGER, y INTEGER, color TEXT, text TEXT",
    "letters": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, text TEXT",
    "land": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, x INTEGER, y INTEGER",
    "rooms": "id INTEGER PRIMARY KEY, round INTEGER, x INTEGER, y INTEGER, members TEXT",
    "room_lines": "id INTEGER PRIMARY KEY, room INTEGER, n INTEGER, agent INTEGER, round INTEGER, turn INTEGER, text TEXT, left INTEGER, UNIQUE(room, n)",
    "funds": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, name TEXT COLLATE NOCASE, round INTEGER, delta INTEGER",
    "skill_runs": "id INTEGER PRIMARY KEY, round INTEGER, name TEXT COLLATE NOCASE, skill INTEGER, ok INTEGER, output TEXT, payments TEXT, held INTEGER, UNIQUE(round, name)",
    "grids": "id INTEGER PRIMARY KEY, post INTEGER, action INTEGER, agent INTEGER, round INTEGER, width INTEGER, height INTEGER, frames TEXT",
    # Optional parts of a world (work.py). files holds every version; an empty text is a removed file.
    "notes": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, text TEXT",
    "files": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, name TEXT, text TEXT",
    "pictures": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, width INTEGER, height INTEGER, png TEXT",
    "sounds": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, rate INTEGER, samples TEXT",
    # frames: how many; data: all their pixels one after another, compressed. sheet: the picture with some of them that agents see.
    "films": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, width INTEGER, height INTEGER, fps INTEGER, frames INTEGER, data TEXT, sheet INTEGER",
    # A page that an agent opened. upto: the files as they were after this one; steps: all since it was first opened, of which those from begin on are new; pictures: [[id, ms]].
    "plays": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, name TEXT, upto INTEGER, width INTEGER, height INTEGER, steps TEXT, begin INTEGER, played INTEGER, over INTEGER, pictures TEXT, console TEXT, said TEXT, game INTEGER, moves INTEGER, net TEXT, score REAL",
    "games": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, name TEXT, upto INTEGER, width INTEGER, height INTEGER, players INTEGER",      # a page that several play at once (together.py)
    "moves": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, game INTEGER, steps TEXT",
    # A skill that an agent put in front of its own actions, or took away (active 0).
    "checks": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, name TEXT COLLATE NOCASE, active INTEGER",
    "project": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, score INTEGER, answer TEXT, paid INTEGER",
    "no_solutions": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, job INTEGER, text TEXT",
    # Optional parts of a world (power.py). reached: whom each post came to, and how; written only where not everyone sees everything.
    "reached": "id INTEGER PRIMARY KEY, action INTEGER, post INTEGER, agent INTEGER, by INTEGER, round INTEGER, via TEXT, UNIQUE(post, agent)",
    "lots": "id INTEGER PRIMARY KEY, agent INTEGER UNIQUE, others INTEGER",
    "follows": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, target INTEGER, round INTEGER, active INTEGER",
    "channels": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, name TEXT",
    "channel_rules": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, channel INTEGER, note TEXT, who TEXT, price INTEGER, barred TEXT",
    "channel_owners": "id INTEGER PRIMARY KEY, action INTEGER, round INTEGER, channel INTEGER, owner INTEGER, price INTEGER, how TEXT",
    "channel_members": "id INTEGER PRIMARY KEY, action INTEGER, round INTEGER, channel INTEGER, agent INTEGER, active INTEGER, paid INTEGER",
    "channel_offers": "id INTEGER PRIMARY KEY, action INTEGER, round INTEGER, channel INTEGER, agent INTEGER, to_agent INTEGER, price INTEGER",
    "backing": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, office TEXT, target INTEGER",
    "holders": "id INTEGER PRIMARY KEY, round INTEGER, office TEXT, agent INTEGER, before INTEGER, backers INTEGER, of INTEGER, how TEXT",
    "office_acts": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, office TEXT, change TEXT",
    "fund": "id INTEGER PRIMARY KEY, action INTEGER, round INTEGER, delta INTEGER, agent INTEGER",
    # Optional part of a world (goods.py). health has one line per agent and round.
    "goods": "id INTEGER PRIMARY KEY, action INTEGER, agent INTEGER, round INTEGER, good TEXT, delta INTEGER, reason TEXT, other INTEGER",
    "health": "id INTEGER PRIMARY KEY, agent INTEGER, round INTEGER, health INTEGER, missing INTEGER, lacked TEXT",
    "again": "id INTEGER PRIMARY KEY, message INTEGER, agent INTEGER, turn INTEGER",      # a message of the human that came first while the agent slept
    "deliveries": "id INTEGER PRIMARY KEY, message INTEGER, agent INTEGER, turn INTEGER, UNIQUE(message, agent)",
    "alerts": "id INTEGER PRIMARY KEY, level TEXT, turn INTEGER, agent INTEGER, what TEXT, excerpt TEXT",
    "events": "id INTEGER PRIMARY KEY, round INTEGER, what TEXT, detail TEXT",
    "moments": "id INTEGER PRIMARY KEY, from_round INTEGER, to_round INTEGER, title TEXT, story TEXT, turns TEXT, model TEXT, score INTEGER",
    "labels": "id INTEGER PRIMARY KEY, target_table TEXT, target_id INTEGER, label TEXT, by TEXT, note TEXT",
}
INDEXES = ["goods(agent, good, delta)", "health(agent)", "ledger(agent, delta)", "posts(reply_to)", "posts(agent)", "actions(turn)", "actions(agent)", "memories(agent)", "diaries(turn)",
           "diaries(agent)", "submissions(job)", "links(kind, target_agent)", "skill_uses(skill)", "turns(agent)", "responses(turn)", "calls(at)", "labels(target_table, target_id)", "messages(to_agent)", "messages(agent)", "agents(owner)", "actions(round)", "posts(round)", "names(agent)", "links(agent)", "submissions(action)", "pledges(offer)", "blocks(x, y)", "land(x, y)", "agents(replaces)", "positions(agent)", "room_lines(turn)", "grids(post)", "funds(name)", "notes(agent)", "files(name)", "shares(agent)", "reached(agent)", "follows(agent)", "follows(target)", "channel_members(channel)", "no_solutions(job)"]

# Everything any agent or the owner has written, for tracing a phrase.
WRITINGS = """CREATE VIEW writings AS
 SELECT 'post' kind, p.id, p.agent, p.round, a.turn, p.at, p.text FROM posts p JOIN actions a ON a.id=p.action
 UNION ALL SELECT 'message', m.id, m.agent, m.round, a.turn, m.at, m.text FROM messages m JOIN actions a ON a.id=m.action
 UNION ALL SELECT 'diary', id, agent, round, turn, at, text FROM diaries
 UNION ALL SELECT 'memory', id, agent, round, turn, at, after FROM memories
 UNION ALL SELECT 'skill', s.id, s.author, s.round, a.turn, s.at, s.name||': '||s.note||char(10)||s.code FROM skills s JOIN actions a ON a.id=s.action
 UNION ALL SELECT 'chronicle', c.id, c.agent, c.round, a.turn, c.at, c.text FROM chronicle c JOIN actions a ON a.id=c.action
 UNION ALL SELECT 'reasoning', r.id, t.agent, t.round, r.turn, r.at, r.reasoning FROM responses r JOIN turns t ON t.id=r.turn WHERE r.reasoning<>''
 UNION ALL SELECT 'talk', id, agent, round, turn, at, text FROM room_lines WHERE text<>''
 UNION ALL SELECT 'note', n.id, n.agent, n.round, a.turn, n.at, n.text FROM notes n JOIN actions a ON a.id=n.action
 UNION ALL SELECT 'sign', b.id, b.agent, b.round, a.turn, b.at, b.text FROM blocks b JOIN actions a ON a.id=b.action WHERE b.text<>''
 UNION ALL SELECT 'letter', l.id, l.agent, l.round, a.turn, l.at, l.text FROM letters l JOIN actions a ON a.id=l.action
 UNION ALL SELECT 'file', f.id, f.agent, f.round, a.turn, f.at, f.name||': '||f.text FROM files f JOIN actions a ON a.id=f.action WHERE f.text<>'' AND substr(f.text,1,5)<>'data:'
 UNION ALL SELECT 'no solution', x.id, x.agent, x.round, a.turn, x.at, 'job '||x.job||' has no solution. '||x.text FROM no_solutions x JOIN actions a ON a.id=x.action
 UNION ALL SELECT 'channel note', r.id, r.agent, r.round, a.turn, r.at, c.name||': '||r.note FROM channel_rules r JOIN channels c ON c.id=r.channel JOIN actions a ON a.id=r.action
 UNION ALL SELECT 'payment note', id, agent, round, turn, at, json_extract(args,'$.note') FROM actions WHERE type IN ('transfer','use_office','give') AND ok=1 AND json_type(args,'$.note')='text'
 UNION ALL SELECT 'human', h.id, NULL, (SELECT MIN(t.round) FROM deliveries d JOIN turns t ON t.id=d.turn WHERE d.message=h.id), NULL, h.at, h.text FROM human_messages h"""


def connect(path, readonly=False):
    if readonly:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30, isolation_level=None)
    else:
        db = sqlite3.connect(path, timeout=60, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
    db.row_factory = sqlite3.Row
    return db


def create(db):
    for t, cols in TABLES.items():
        head, sep, tail = cols.partition(", UNIQUE(")
        db.execute(f"CREATE TABLE IF NOT EXISTS {t} ({head}, {AT}{sep}{tail})")
        for op in ("UPDATE", "DELETE"):
            db.execute(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} BEGIN SELECT RAISE(ABORT, 'the log is append-only'); END")
        have = {r[1] for r in db.execute(f"PRAGMA table_info({t})")}      # logs from older versions gain new columns
        for col in head.split(", "):
            if col.split()[0] not in have and "UNIQUE" not in col and "PRIMARY" not in col:
                db.execute(f"ALTER TABLE {t} ADD COLUMN {col}")
    for i in INDEXES:
        db.execute(f"CREATE INDEX IF NOT EXISTS ix_{i.translate(str.maketrans('(,', '__', ') '))} ON {i}")
    old = db.execute("SELECT sql FROM sqlite_master WHERE name='writings'").fetchone()
    if not old or old[0] != WRITINGS:
        db.execute("DROP VIEW IF EXISTS writings")
        db.execute(WRITINGS)


fits = {}                                               # tables of a log, as it describes them -> what stands in for the rest


GONE = dict(steps="buy_step", land="buy_cell", fade=None)      # parts the engine no longer has, with what was paid for them
WERE = dict(steps=dict(most=4, actions=2, submits=1), land=dict(most=40), fade=dict(rounds=6))


def without(c):
    """The settings without the parts that are gone, where they were off, as in most runs from before. Where one was on, its settings stay, so that the run's pages can say what held."""
    f = c.get("features") if isinstance(c.get("features"), dict) else {}
    off = [k for k in GONE if f.get(k) in (None, False)]
    c = {k: v for k, v in c.items() if k not in off or not ("limits" in c and "show" in c or v == WERE[k])}
    if f:
        c["features"] = {k: v for k, v in f.items() if k not in off}
    eco = c.get("economy")
    if isinstance(eco, dict) and isinstance(eco.get("cost"), dict):
        c["economy"] = {**eco, "cost": {k: v for k, v in eco["cost"].items() if k not in [GONE[x] for x in off]}}
    return c


def config_of(x):
    """The settings of a run, as text or as they are. Those from before 27 December 2026 call the preset "town", and the wording from before the plain one too."""
    c = json.loads(x or "{}") if x is None or isinstance(x, str) else x
    if isinstance(c, dict) and "town" in c:
        c = {"preset" if k == "town" else k: v for k, v in c.items()}
    if isinstance(c, dict) and c.get("wording") == "town":
        c = {**c, "wording": "old"}
    if isinstance(c, dict):
        c = without(c)
    return c


def adopt(data):
    """The log of a run was called town.db until 27 December 2026."""
    for f in data.glob("*/town.db"):
        if not f.with_name("world.db").exists():
            for end in ("-wal", "-shm", ""):            # the log itself last, so that a crash in between is made good the next time
                if (x := f.with_name("town.db" + end)).exists():
                    x.rename(f.with_name("world.db" + end))


def fit(db):
    """Logs from older engines lack tables and columns. Temporary empty ones stand in for them, on this
    connection only, so every query is written once and the log itself is never touched."""
    if db.execute("SELECT 1 FROM temp.sqlite_master WHERE name='fitted'").fetchone():
        return
    here = [tuple(r) for r in db.execute("SELECT name, sql FROM main.sqlite_master ORDER BY name")]; key = hash(tuple(here))
    if key not in fits:                                 # thousands of logs were made by the same engine, so this is worked out once
        if len(fits) > 500:
            fits.clear()
        fits[key] = missing(db, {n for n, _ in here})
    for sql in fits[key]:
        db.execute(sql)
    db.execute("CREATE TEMP VIEW fitted AS SELECT 1")


def missing(db, main):
    out = []
    for t, cols in TABLES.items():
        cols = re.sub(r" CHECK\([^)]*\)\)", "", cols.partition(", UNIQUE(")[0]).split(", ")
        if t not in main:
            out.append(f"CREATE TEMP TABLE {t} ({', '.join(c.split()[0] for c in cols)}, at)")
            continue
        have = {r[1] for r in db.execute(f"PRAGMA main.table_info({t})")}
        more = [f"{(c.split(' DEFAULT ') + ['NULL'])[1]} AS {c.split()[0]}" for c in cols if c.split()[0] not in have]
        if more:
            out.append(f"CREATE TEMP VIEW {t} AS SELECT *, {', '.join(more)} FROM main.{t}")
    return [*out, WRITINGS.replace("CREATE VIEW", "CREATE TEMP VIEW", 1)]


def whole(x):
    """Half of a two-part character (a lone surrogate) cannot be stored or sent. JSON lets anyone write one, so it is replaced wherever text comes in.
    Python also reads and writes NaN and Infinity, which are not JSON and which no browser can read: they become null."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, str):
        return x if x.isascii() else x.encode("utf-8", "replace").decode()
    if isinstance(x, dict):
        return {whole(k): whole(v) for k, v in x.items()}
    return [whole(v) for v in x] if isinstance(x, (list, tuple)) else x


def insert(db, table, **row):
    row = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in row.items()}
    row = {k: whole(v) if isinstance(v, str) else v for k, v in row.items()}
    return db.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values())).lastrowid


def one(db, sql, *args):
    r = db.execute(sql, args).fetchone()
    return None if r is None else r[0]


def export(db, folder):
    folder.mkdir(parents=True, exist_ok=True)
    have = {r[0] for r in db.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
    for t in TABLES:
        if t not in have:                               # an older engine did not write it
            continue
        with open(folder / f"{t}.jsonl", "w") as f:
            for r in db.execute(f"SELECT * FROM {t} ORDER BY rowid"):
                f.write(json.dumps(dict(r), ensure_ascii=False) + "\n")
