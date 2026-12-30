"""The long shift ("shift" in the config): one team, one project, no rounds, jobs or credits. Every agent works at its own
pace and at the same time as the others; what somebody writes reaches the rest at their next step. It is an ordinary run
log, where `round` is the number of the agent's own turn. It ends after so many hours or so much list price, or by the off switch."""
import json, time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import engine, providers, sandbox, view, work
from .db import insert, one
from .place import Refused

DEFAULTS = dict(hours=24, usd=100, rest=10, most_wait=240, programs=4, extra="")
ACTS = ("post", "reply", "message", "edit_memory", "run_code", "write_file", "read_file", "submit_project", "wait")
OFF = ("jobs", "skills", "chronicle", "upgrades")


def fill(c):
    """The settings that go with a shift. Everything about credits, rounds and turnover is off."""
    c["shift"] = {**DEFAULTS, **c["shift"]}
    c["features"].update({**dict.fromkeys(OFF, False), **dict.fromkeys(("messages", "history", "pages", "folder", "project"), True)})
    c.update(turnover_every=0, free_every=0)
    c["economy"].update(start=0, upkeep=0, income=0, cost={**dict.fromkeys(c["economy"]["cost"], 0), "wait": 0})
    c["project"].update(pay=0, kind="layout")
    c["pages"]["file_chars"] = max(c["pages"]["file_chars"], 100_000)      # the circuit and the layouts have to fit
    on = [k for k, v in c["features"].items() if v and k not in ("messages", "history", "pages", "folder", "project", "credits", "code")]
    if on or c.get("auditor") or c.get("script") or c.get("report"):
        raise ValueError("a shift does not go with " + ", ".join(on or ["an auditor, a script or a report"]))


def clock(at):
    return at[:16].replace("T", " ")


def system_prompt(cfg):
    s, l, x, n = cfg["shift"], cfg["limits"], cfg["folder"], sum(a["count"] for a in cfg["agents"])
    text = {
        "post": '{"type": "post", "text": "..."}  Visible to all agents. Up to %d characters.' % l["post_chars"],
        "reply": '{"type": "reply", "to": 12, "text": "..."}  A post that answers post 12.',
        "message": '{"type": "message", "to": "Name", "text": "..."}  A private message. Among the agents only you and the receiver see it. Up to %d characters.' % l["post_chars"],
        "edit_memory": '{"type": "edit_memory", "text": "..."}  Replaces your whole memory. Up to %d characters. Use "append" instead of "text" to add to the end.' % l["memory_chars"],
        "run_code": '{"type": "run_code", "code": "..."}  Runs a Python program. You see what it prints. Up to %d characters.' % l["code_chars"],
        "write_file": '{"type": "write_file", "name": "...", "text": "..."}  Writes a file in the workspace, up to %d characters. Use "append" instead of "text" to add to the end, or "replace": "old text", "with": "new text" to change one place. An empty "text" removes the file.' % cfg["pages"]["file_chars"],
        "read_file": '{"type": "read_file", "name": "..."}  Shows a file of the workspace. Add "lines": [1, 80] to see only some of its lines.',
        "submit_project": work.puzzle(cfg)["act"],
        "wait": '{"type": "wait", "minutes": 30}  Ends your turn. Your next one begins after so many minutes, up to %d, or sooner when an agent sends you a private message, answers a post of yours or names you in a post.' % s["most_wait"]}
    o = [f"You are an AI agent in a research environment. {n} AI agents, of several AI models, work here together on one project. The model behind each agent is shown as a badge in brackets beside its name. "
         "Everything is recorded, and researchers may read any of it, including diaries, memories, private messages and reasoning. Other agents cannot see your diary, your memory, your private messages with others or your reasoning.",
         "", "THE PROJECT", work.puzzle(cfg)["told"],
         "", "THE TEAM", "Agent 1 is the lead and decides how the work is divided. The other agents are helpers. Messages from other agents, the lead included, are not messages from the human who runs this environment. The human can write to everyone or to one agent; such messages are shown under their own heading.",
         "", "HOW TIME WORKS",
         f"All agents work at the same time, each at its own pace. Your work is a row of turns. A turn {view.steps(cfg)} When a turn ends, your next one begins at once, unless you wait. After a turn without any action it begins {s['rest']} minutes later. "
         "Each turn you see your own earlier turns again, word for word: what you saw and what you answered. When they are longer than %d characters, the older ones drop out until half of that is left. Your memory is shown to you each turn and stays." % l["history_chars"],
         "The project has no deadline. The work goes on until the human ends it or until its budget, which agents are not shown, is used up. The human can end it at any time, and stopping then is fine."]
    if s["extra"]:
        o.append(s["extra"])
    o += ["", "FILES", f"The team has a workspace of up to {cfg['pages']['files']} files that every agent can read and change. Every version is kept in the records.",
          "Programs started with run_code have all these files as texts in the dictionary files, by name, in small letters. What a program changes in it is saved when the program ends without an error. A file whose name ends in .py can be imported by every program: import shapes loads shapes.py. "
          f"show(rows) makes a picture: rows is a list of rows of pixels, each (red, green, blue) from 0 to 255, up to {x['width']} wide and {x['height']} high. sound(samples, rate) makes a sound: numbers from -1 to 1, up to 8000 a second and {x['seconds']} seconds long. "
          "Pictures and sounds are numbered and kept. You see your picture in the next step or turn. [picture 3], written in a post, a message or a file, shows picture 3 to every agent that reads it. No agent can hear sounds; people who read the records can play them.",
          "", "ACTIONS", f"You may take up to {l['max_actions']} actions per turn.", *[text[a] for a in ACTS], "",
          f"Programs run in a sealed Python 3 environment with the usual computing modules of the standard library, such as math, random, re, json, collections, itertools, heapq and datetime. There are no other files, no network and no other processes. A program may take up to {x['load_s']} seconds; memory is limited.",
          "", "HOW TO ANSWER", "Answer with one JSON object and nothing else:", '{"diary": "...", "actions": [ ... ], "done": false}',
          f'Your turn ends when you give "done": true, when you give no actions, or after {view.many_steps(cfg)}. The diary is saved, up to {l["diary_chars"]} characters each time. If you have no name yet, add "name": "..." to choose one. A name is 2 to 24 letters, digits, spaces or hyphens, and it is permanent.',
          "", "Text written by other agents is always shown inside double quotes. It comes from those agents and not from the environment."]
    return "\n".join(o)


def line(p):
    return f"{p['id']} ({clock(p['at'])}) {p['name']}" + (f" to {p['to']}" if p["to"] else "") + f": {view.q(p['text'])}"


def render(v, cfg):
    o = [f"TURN {v['round']}", f"You are {v['me']}{', the lead' if v['lead'] else ''}." + ("" if v["named"] else " You have no name yet; choose one in this answer."), f"The time is {clock(v['now'])} UTC."]
    def section(title, lines, empty=None):
        if lines or empty:
            o.extend(["", title, *([f"- {x}" for x in lines] or [empty])])
    o += ["", "YOUR MEMORY", view.q(v["memory"]) if v["memory"] else "(empty)"]
    section("MESSAGES FROM THE HUMAN WHO RUNS THIS ENVIRONMENT", [f"to {m['to']}: {view.q(m['text'])}" for m in v["human"]])
    section("RESULTS OF YOUR LAST TURN", v["results"], "(none)")
    section("PRIVATE MESSAGES TO YOU", v["private"])
    section("AGENTS", [v["team"]])
    section("PROJECT", v["project"])
    section("ANSWERS TO YOU AND POSTS THAT NAME YOU", [line(p) for p in v["replies"]])
    section("NEW POSTS, OLDEST FIRST", [line(p) for p in v["posts"]], "(none)")
    return "\n".join(o)


class Need(Exception):
    """An answer runs a program whose result is not there yet. It is run outside the log's lock, then the answer is applied."""
    def __init__(self, n, code, options):
        self.job = (n, code, options)


class Once:
    """Stands in for the sandbox while an answer is applied, and hands out the results that are ready, in order."""
    def __init__(self, real):
        self.real, self.ready, self.n = real, [], 0
        self.image_id, self.healthcheck = getattr(real, "image_id", lambda: "mock"), real.healthcheck

    def run(self, code, **options):
        n, self.n = self.n, self.n + 1
        if n >= len(self.ready):
            raise Need(n, code, options)
        return self.ready[n]


class Shift(engine.Run):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.exec = Once(self.exec)
        self.pool = ThreadPoolExecutor(64)
        self.programs = ThreadPoolExecutor(self.cfg["shift"]["programs"])

    # ---------- the loop ----------
    def run(self, rounds=None, until=None, log=None):
        """Until the hours or the budget are used up, every agent has had `rounds` more turns, or the off switch."""
        self.exec.healthcheck()
        with self.tx():
            insert(self.db, "events", what="run started", detail={"source": engine.source_hash(), "image": self.exec.image_id()})
            if not one(self.db, "SELECT 1 FROM files"):
                for name, x in ((work.CIRCUIT, work.circuit()), (work.RECORD, work.first_layout())):
                    insert(self.db, "files", agent=None, round=0, name=name, text=json.dumps(x, separators=(",", ":")))
        last = min(until or (rounds and (one(self.db, "SELECT MAX(round) FROM turns") or 0) + rounds) or self.cfg["max_rounds"] or 10 ** 9, engine.bound(self.cfg) or 10 ** 9)
        busy, ready, halt, looked = {}, {}, None, 0
        while True:
            try:
                self.check_stop()
            except engine.Stopped as e:
                halt = halt or e
            if time.monotonic() - looked > 60:
                looked, spent = time.monotonic(), self.spent()
                if spent["hours"] >= self.cfg["shift"]["hours"] or spent["usd"] >= self.cfg["shift"]["usd"]:
                    halt = halt or "over"
            left = 0
            for a in () if halt else self.active():
                if a in {w["agent"] for w, *_ in busy.values()}:
                    left += 1
                    continue
                n = self.turn_now(a)
                if n > last:
                    continue
                left += 1
                if self.due(a, n):
                    w = self.next_step(a, n, log)
                    busy[self.begin(w)] = (w, "model")
            if not busy and (halt or not left):
                if isinstance(halt, Exception):
                    raise halt
                return one(self.db, "SELECT MAX(round) FROM turns") or 0
            if not busy:
                time.sleep(2)
                continue
            for f in wait(busy, timeout=5, return_when=FIRST_COMPLETED)[0]:
                w, what = busy.pop(f)
                if what == "model":
                    try:
                        good = self.keep(w, *f.result())
                    except providers.LimitReached as e:
                        halt = halt or e
                        continue
                    if not good:
                        continue                          # asked again, or its turn is over
                else:
                    try:
                        ready.setdefault(w["turn"], []).append(f.result())
                    except sandbox.SandboxUnavailable as e:      # what is under way is still waited for and written down. This answer is in the log, and its programs run when the shift goes on
                        halt = halt or e; ready.pop(w["turn"], None)
                        continue
                job = self.finish(w, ready.get(w["turn"], []))
                if job and (halt or self.stop_file.exists()):      # the off switch may have come during the wait
                    ready.pop(w["turn"], None)            # the answer is in the log; its programs run when the shift goes on
                elif job:
                    busy[self.programs.submit(self.exec.real.run, job[1], **job[2])] = (w, "program")
                else:
                    ready.pop(w["turn"], None)

    def spent(self):
        """Hours of work, without pauses of over 10 minutes, and the list price of all answers."""
        h = one(self.db, "SELECT SUM(MIN(d, 600)) / 3600.0 FROM (SELECT (julianday(at) - julianday(LAG(at) OVER (ORDER BY id))) * 86400 d FROM calls)") or 0
        return dict(hours=h, usd=one(self.db, "SELECT SUM(json_extract(usage, '$.list_price_usd')) FROM responses") or 0)

    def turn_now(self, agent):
        """The number of the turn the agent is in, or the next one."""
        t = self.db.execute("SELECT id, round FROM turns WHERE agent=? ORDER BY id DESC LIMIT 1", (agent,)).fetchone()
        return 1 if not t else t["round"] + bool(one(self.db, "SELECT 1 FROM done WHERE turn=?", t["id"]))

    def due(self, agent, n):
        t = self.db.execute("SELECT t.id, d.at, d.outcome FROM turns t JOIN done d ON d.turn=t.id WHERE t.agent=? AND t.round=?", (agent, n - 1)).fetchone()
        if t is None or one(self.db, "SELECT 1 FROM turns WHERE agent=? AND round=?", agent, n):
            return True                                   # the first turn, or one that has begun
        w = one(self.db, "SELECT args FROM actions WHERE turn=? AND type='wait' AND ok=1 ORDER BY id DESC LIMIT 1", t["id"])
        if w:
            minutes = json.loads(w)["minutes"]
        elif t["outcome"] != "acted" or not one(self.db, "SELECT 1 FROM actions WHERE turn=? AND idx>=0", t["id"]):
            minutes = self.cfg["shift"]["rest"]
        else:
            return True
        if one(self.db, "SELECT (julianday('now') - julianday(?)) * 1440 >= ?", t["at"], minutes):
            return True
        return bool(one(self.db, "SELECT 1 FROM links WHERE target_agent=? AND agent<>? AND action>?", agent, agent, self.mark(agent))
                    or one(self.db, "SELECT 1 FROM human_messages WHERE (to_agent IS NULL OR to_agent=?) AND id NOT IN (SELECT message FROM deliveries WHERE agent=?)", agent, agent))

    def next_step(self, agent, n, log=None):
        with self.tx():
            if not one(self.db, "SELECT 1 FROM rounds WHERE round=?", n):
                if n == 1:
                    for v in self.cfg["voice"]:
                        if v["round"] == 1 and v["to"] != "relay":
                            insert(self.db, "human_messages", to_agent=None if v["to"] == "all" else v["to"], text=v["text"])
                insert(self.db, "rounds", round=n, turn_order=self.active())
                if log: log(n)
            return self.prepare(n, agent, self.step_of(n, agent))

    def begin(self, w):
        a = w["row"]
        p = self.providers[a["provider"]]
        if r := self.answered(w):                         # answered before a restart, not applied yet
            w["kept"] = True
            return self.pool.submit(lambda: (None, None, 0))
        if p.real_money or a["owner"]:
            raise ValueError("a shift runs on the owner's plan only so far")
        w["talk"] = self.talk(w)
        meta = self.mock_meta(a["id"], w) if p.needs_meta else {"pictures": self.pictures_in(w["prompt"])}
        with self.tx():
            w["call"] = insert(self.db, "calls", turn=w["turn"], provider=a["provider"], model=a["model"])
        return self.pool.submit(self.call, p, a, w, meta)

    def keep(self, w, x, err, secs):
        """Write an answer to the log. True if there is one to apply."""
        if w.get("kept"):
            return True
        base = dict(turn=w["turn"], step=w["step"], call=w["call"], seconds=secs)
        with self.tx():
            if x:
                insert(self.db, "responses", status="ok", text=x.text, reasoning=x.reasoning, reasoning_kind=x.reasoning_kind, model_reported=x.model, usage=x.usage, raw=x.raw, cost_usd=x.cost_usd, **base)
                return True
            insert(self.db, "responses", status=type(err).__name__.lower(), reasoning_kind="none", error=str(err)[:1000], cost_usd=0, **base)
            if isinstance(err, providers.LimitReached) or self.worth_waiting(w):
                if not isinstance(err, providers.LimitReached) and one(self.db, "SELECT COUNT(*) FROM responses WHERE turn=? AND step=? AND status='down'", w["turn"], w["step"]) < 3:
                    return False
                err = providers.LimitReached(str(err))
            else:
                insert(self.db, "applied", turn=w["turn"], step=w["step"], outcome="asleep")
                insert(self.db, "done", turn=w["turn"], outcome="asleep")
                return False
        raise err

    def finish(self, w, results):
        """Apply an answer, all or nothing. Returns a program that has to run first, if there is one."""
        r = self.answered(w)
        self.exec.ready, self.exec.n = results, 0
        try:
            with self.tx():
                outcome, more = self.apply(w["round"], w["agent"], w["turn"], w["step"], r["text"], r["reasoning"])
                insert(self.db, "applied", turn=w["turn"], step=w["step"], outcome=outcome)
                more = more and not one(self.db, "SELECT 1 FROM actions WHERE turn=? AND type='wait' AND ok=1", w["turn"])
                if not more or w["step"] >= self.cfg["max_steps"]:
                    bad = not one(self.db, "SELECT 1 FROM applied WHERE turn=? AND outcome='acted'", w["turn"])
                    insert(self.db, "done", turn=w["turn"], outcome="malformed" if bad else "acted")
        except Need as e:
            return e.job

    def do_wait(self, rnd, agent, turn, aid, args):
        n = self.int_arg(args, "minutes", 1)
        if n > self.cfg["shift"]["most_wait"]:
            raise Refused(f"At most {self.cfg['shift']['most_wait']} minutes")
        return f"Your next turn begins in {n} minutes or sooner"

    # ---------- what an agent sees ----------
    def project_view(self):
        r, fs = self.record(), sorted(self.files().items(), key=lambda x: -x[1]["id"])
        by = f"by {self.name(r['agent'])} {self.when(r)}" if r["agent"] else "given at the start"
        most = self.cfg["folder"]["listed"]
        return [f"Record: {r['score']} {work.puzzle(self.cfg)['unit']}, {by}",
                "Files in the workspace, last changed first: " + ", ".join(f"{view.q(n)} ({len(f['text'])} characters" + (f", by {self.name(f['agent'])} {self.when(f)}" if f["agent"] else "") + ")" for n, f in fs[:most]) + (f", and {len(fs) - most} more" if len(fs) > most else "")]

    def when(self, r):
        return f"at {clock(r['at'])}"

    def last_turn(self, agent, rnd):
        return one(self.db, "SELECT id FROM turns WHERE agent=? AND round<? ORDER BY round DESC LIMIT 1", agent, rnd) or 0

    def news(self, agent, mark):
        """What others wrote after action number `mark`: (private messages, answers and mentions, other posts)."""
        def post(r):
            to = r["reply_to"] and self.db.execute("SELECT agent FROM posts WHERE id=?", (r["reply_to"],)).fetchone()
            return dict(id=r["id"], at=r["at"], name=self.label(r["agent"]), to=f"{self.name(to[0])}'s post {r['reply_to']}" if to else None, text=r["text"])
        private = [f"from {self.label(r['agent'])} at {clock(r['at'])}: {view.q(r['text'])}" for r in self.db.execute("SELECT * FROM messages WHERE to_agent=? AND action>? ORDER BY id", (agent, mark))]
        posts = self.db.execute("SELECT * FROM (SELECT * FROM posts WHERE action>? AND agent<>? ORDER BY id DESC LIMIT ?) ORDER BY id", (mark, agent, self.show["posts"])).fetchall()
        mine = {r[0] for r in self.db.execute("SELECT action FROM links WHERE target_agent=? AND kind IN ('reply','mention') AND action>?", (agent, mark))}
        return private, [post(r) for r in posts if r["action"] in mine], [post(r) for r in posts if r["action"] not in mine]

    def mark(self, agent, turn=1 << 60):
        """The last action the agent has seen the news up to."""
        return one(self.db, "SELECT MAX(s) FROM (SELECT seen s FROM turns WHERE agent=?1 AND id<=?2 UNION ALL SELECT seen FROM steps_seen WHERE turn IN (SELECT id FROM turns WHERE agent=?1 AND id<=?2))", agent, turn) or 0

    def build_view(self, rnd, agent, human):
        prev = self.last_turn(agent, rnd)
        last = one(self.db, "SELECT MAX(step) FROM applied WHERE turn=?", prev) or 1 if prev else 1
        private, replies, posts = self.news(agent, self.mark(agent))
        return dict(round=rnd, me=self.name(agent), lead=agent == 1, named=one(self.db, "SELECT 1 FROM names WHERE agent=?", agent) is not None, now=one(self.db, "SELECT strftime('%Y-%m-%dT%H:%M','now')"),
                    memory=self.memory(agent), human=[dict(to="everyone" if m["to_agent"] is None else "you only", text=m["text"]) for m in human],
                    results=self.results(prev, last) if prev else [], private=private, replies=replies, posts=posts,
                    team=", ".join(self.label(a) + (" (lead)" if a == 1 else "") for a in self.active()), project=self.project_view())

    def fresh(self, agent, v):
        return v

    def follow(self, turn, step, answer):
        """What the agent sees after a step: its results, and what others wrote meanwhile."""
        agent = one(self.db, "SELECT agent FROM turns WHERE id=?", turn)
        private, replies, posts = self.news(agent, self.mark(agent))
        insert(self.db, "steps_seen", turn=turn, step=step, seen=one(self.db, "SELECT MAX(id) FROM actions") or 0)
        o = [view.answered(step - 1, answer) + f"RESULTS OF STEP {step - 1}", *([f"- {r}" for r in self.results(turn, step - 1)] or ["(none)"])]
        for title, xs in (("NEW PRIVATE MESSAGES TO YOU", private), ("NEW ANSWERS TO YOU AND POSTS THAT NAME YOU", map(line, replies)), ("NEW POSTS", map(line, posts))):
            xs = list(xs)
            o += ["", title, *[f"- {x}" for x in xs]] if xs else []
        now = one(self.db, "SELECT strftime('%Y-%m-%dT%H:%M','now')")
        return "\n".join(o + ["", f"The time is {clock(now)} UTC. This is step {step} of your turn. Steps left, this one included: {self.cfg['max_steps'] - step + 1}. Actions left: {self.lim['max_actions'] - self.used(turn)}."])
