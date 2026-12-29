"""What whoever makes a world can add to it in their own words: instructions (`brief`), and tools (`tools`) that agents use like any
other action. A tool is a program that runs in the sandbox and keeps a state between uses, so it can be a bank, a game or an oracle;
or a tool on a server outside, reached over MCP (mcp.py) through a connection that only its owner's worker can open.
And `search`: everything that was said to all, found by its words; `ask`: another AI model answers one question, paid by the owner of the
agent; `numpy`: programs can use numpy; `lean`: agents can have proofs checked (lean.py); `poll`: a question that every agent is asked again every few rounds."""
import ast
import hashlib, json, re

from . import lean, mcp, view
from .db import insert, one, whole

DEFAULTS = dict(brief="", tools=[], tool=dict(output=4000, input=6000, state=200_000), find=dict(found=10, shown=300), poll=None, ask=dict(each=3, chars=12_000, answer=6000))
NEW = ("search", "tools", "ask", "numpy", "lean", "poll")
MOST, BRIEF, NOTE, CODE = 100, 100_000, 5000, 200_000
NAME = r"[a-z][a-z0-9_]{1,39}"


def refused(text):
    from .place import Refused      # world reads view, and view reads this file
    return Refused(text)


def check(c):
    """The features follow from what is there."""
    ts = c.get("tools") or []
    if not isinstance(c.get("brief") or "", str) or len(c.get("brief") or "") > BRIEF:
        raise ValueError(f"the instructions hold up to {BRIEF} characters")
    if not isinstance(ts, list) or len(ts) > MOST:
        raise ValueError(f"a world has up to {MOST} tools")
    for t in ts:
        if not isinstance(t, dict) or not re.fullmatch(NAME, str(t.get("name"))) or not isinstance(t.get("note"), str) or not 1 <= len(t["note"]) <= NOTE:
            raise ValueError(f"a tool needs a name of small letters, digits and _, and a description of up to {NOTE} characters")
        if ("code" in t) == ("server" in t) or "code" in t and not (isinstance(t["code"], str) and 0 < len(t["code"]) <= CODE):
            raise ValueError("a tool is either a program or a tool on a server")
        if odd := set(t) - {"name", "note", "code", "server", "tool", "schema", "host", "ends", "rounds"}:
            raise ValueError(f"the tool {t['name']} has no setting {', '.join(sorted(odd))}")
        if "code" in t:
            try:                                        # reading only: it runs nowhere but in the sandbox
                ast.parse(t["code"])
            except (SyntaxError, ValueError, MemoryError, RecursionError) as e:
                raise ValueError(f"the program of the tool {t['name']} is not valid Python" + (f": {e.msg} in line {e.lineno}" if isinstance(e, SyntaxError) else "")) from None
        if t.get("ends", False) is not False and (t["ends"] is not True or "code" not in t or c.get("shift")):
            raise ValueError('"ends" is true or false, and only a program in a run with rounds can have it')
        if t.get("rounds", False) is not False and (t["rounds"] is not True or "code" not in t or c.get("shift")):
            raise ValueError('"rounds" is true or false, and only a program in a run with rounds can have it')
    if len({t["name"] for t in ts}) < len(ts):
        raise ValueError("two tools have the same name")
    c["features"]["tools"], p = bool(ts), c.get("poll")
    if p is not None:
        ok = isinstance(p, dict) and set(p) == {"question", "answers", "every"} and isinstance(p["question"], str) and 5 <= len(p["question"]) <= 500 and type(p["every"]) is int and 1 <= p["every"] <= 100
        if not ok or not isinstance(p["answers"], list) or not 2 <= len(p["answers"]) <= 6 or not all(isinstance(a, str) and a.strip() == a and 1 <= len(a) <= 80 and "\n" not in a for a in p["answers"]) or len({a.lower() for a in p["answers"]}) < len(p["answers"]):
            raise ValueError("a question to every agent needs 5 to 500 characters, 2 to 6 different answers of up to 80 characters, and a number of rounds from 1 to 100")
        if c.get("shift"):
            raise ValueError("a question to every agent is not a setting of this kind of world")
    c["features"]["poll"] = p is not None


def over(db, cfg):
    """Whether the run ends before its last round: a tool that may end it ("ends": true) has said so, with {"over": true} in the state it keeps, or with `all_pass` nobody wanted to do anything more."""
    return cfg.get("all_pass") is True and passed(db) or any(one(db, "SELECT CASE WHEN json_valid(state) THEN json_type(state,'$.over')='true' END FROM tool_uses WHERE name=? AND ok=1 AND state IS NOT NULL ORDER BY id DESC LIMIT 1", t["name"]) for t in cfg.get("tools") or [] if t.get("ends") is True)


def passed(db):
    """Whether every agent had its turn in the newest round and did nothing in it but pass. One that could not be asked has not passed."""
    r = db.execute("SELECT round, turn_order FROM rounds ORDER BY round DESC LIMIT 1").fetchone(); order = json.loads(r[1] or "[]") if r else []
    return bool(order) and len(order) == one(db, """SELECT COUNT(*) FROM turns t JOIN done d ON d.turn=t.id AND d.outcome='acted' WHERE t.round=?
        AND NOT EXISTS(SELECT 1 FROM actions a WHERE a.turn=t.id AND a.type<>'pass')""", r[0])


def luck(cfg):
    """A number for tools to draw from: the same in runs that start alike. The seed itself stays hidden, since coming jobs and their tests follow from it."""
    return int(hashlib.sha256(f"{cfg['seed']}:tools".encode()).hexdigest()[:12], 16)


def told(cfg):
    """The owner's part of the instructions, word for word."""
    o, who = [], {"agent": "The AI agent that runs this", "unsaid": ""}.get(cfg.get("runner"), "The people who set this up")
    if cfg.get("brief"):
        o += ["", f"FROM {who.upper()}" if who else "INSTRUCTIONS", cfg["brief"].strip()]
    if cfg.get("tools"):
        o += ["", "TOOLS", (f"{who} {'has' if 'agent' in who else 'have'} added these tools. " if who else "") + "Use one with use_tool."]
        for t in cfg["tools"]:
            schema = json.dumps(t["schema"], ensure_ascii=False) if t.get("schema") else ""
            o.append(f"  {t['name']}: {' '.join(t['note'].split())}" + (f" Its input: {schema}" if schema and len(schema) <= 3000 else "") + (f" (It runs outside this environment, at {t['host']}, and what you put in is sent there.)" if t.get("server") else "") + (" (It can end everything here: when it says that it is over, the current round is the last.)" if t.get("ends") else "") + (" (It also runs by itself when a round begins. What it then says to you stands under FROM THE TOOLS.)" if t.get("rounds") else ""))
    return o


ASKED = "An AI agent in a recorded research environment asks you something. Answer it in plain text. Nothing you write is run, and you will not hear from it again."

TEXTS = dict(ask_model='{"type": "ask_model", "model": "...", "text": "..."}  Asks another AI model, up to 3 times a turn. It sees only this text, remembers nothing and can do nothing here; its answer comes back to you alone. Leave out "text" to see which models you can ask.',
             check_proof='{"type": "check_proof", "statement": "∀ a b : Nat, a + b = b + a", "proof": "by intro a b; omega"}  Lean 4 checks whether the proof proves the statement. Both are in the language of Lean, with its standard library and without Mathlib. If more is needed than one term, the proof can be a file that has theorem solution : Goal. Only you see what Lean says.',
             use_tool='{"type": "use_tool", "name": "...", "input": {...}}  Uses one of the tools listed under TOOLS.',
             answer='{"type": "answer", "choice": "..."}  Answers the question shown under QUESTION, once in that round, with one of the answers listed there. Other agents do not see your answer.',
             search='{"type": "search", "query": "..."}  Finds posts and shared files that have these words, newest first, also those you no longer see. Add "from": "Name" for the posts of one agent. Use "post": 12 instead of "query" to read post 12 in full.')


ACCEPTED = "Lean accepts the proof of"            # experiment.py counts these


class Tools:
    """Mixed into the engine's World."""
    def above(self):
        """Who wrote what no agent wrote, in the words this world was given."""
        return {"agent": "the AI agent that runs this", "unsaid": "nobody here"}.get(self.cfg.get("runner"), "the human")

    def do_use_tool(self, rnd, agent, turn, aid, args):
        c = self.cfg["tool"]
        t = next((t for t in self.cfg["tools"] if t["name"] == args.get("name")), None)
        if not t:
            raise refused("There is no such tool")
        given = args.get("input")
        if len(json.dumps(given)) > c["input"]:
            raise refused(f"The input is longer than {c['input']} characters")
        state = paid = None
        if t.get("server"):
            ok, out = self.reach_out(t, given)
        else:
            ok, out, state, paid = self.run_tool(t, given, self.name(agent), rnd)
        said = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        insert(self.db, "tool_uses", action=aid, agent=agent, round=rnd, name=t["name"], input=json.dumps(given), ok=int(ok), output=said[:200_000], state=state if ok else None)
        got = self.credits_from(paid, rnd, aid) if ok and isinstance(paid, dict) and self.on("credits") else ""
        return f"{t['name']} {'returned' if ok else 'failed:'} {view.q(view.short(said, c['output']))}{got}"

    def run_tool(self, t, given, caller, rnd):
        """(whether it worked, what it says, what it keeps, whom it pays). caller: None when the engine runs it at the start of a round."""
        old = one(self.db, "SELECT state FROM tool_uses WHERE name=? AND ok=1 AND state IS NOT NULL ORDER BY id DESC LIMIT 1", t["name"])
        r = self.exec.run(t["code"], "run", [[given, json.loads(old) if old else None, {"caller": caller, "round": rnd, "agents": [self.name(a) for a in self.active()], "seed": luck(self.cfg)}]])
        v = r.calls[0] if r.calls else {"ok": False, "error": r.error or "It did not run"}
        if r.error or not v.get("ok"):
            return False, str(r.error or v.get("error"))[:500], None, None
        out = whole(v.get("value"))
        if not isinstance(out, list) or len(out) not in (2, 3):
            return False, "The tool must return [output, state]", None, None
        out, state, paid = [*out, None][:3]; state = json.dumps(state)
        if len(state) > self.cfg["tool"]["state"]:
            return False, f"The tool wants to keep more than {self.cfg['tool']['state']} characters", None, None
        return True, out, state, paid

    def tools_begin(self, rnd):
        """Runs each tool that has "rounds" once, before the first turn of a round. It returns [what agents read, state]: one text for all, or {name: text}.
        In the log it is a use without an agent, with what each agent reads by its number, since a name can still change."""
        for t in self.cfg["tools"]:
            if not t.get("rounds") or one(self.db, "SELECT 1 FROM tool_uses WHERE name=? AND round=? AND agent IS NULL", t["name"], rnd) or one(self.db, "SELECT 1 FROM turns WHERE round=?", rnd):
                continue
            self.check_stop()
            ids = {self.name(a): a for a in self.active()}; ok, out, state, paid = self.run_tool(t, None, None, rnd); most = self.cfg["tool"]["output"]
            if ok:
                text = lambda x: view.short(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False), most)
                out = json.dumps({str(ids[k]): text(x) for k, x in out.items() if k in ids and x} if isinstance(out, dict) else {"all": text(out)} if out else {}, ensure_ascii=False)
            with self.tx():
                insert(self.db, "tool_uses", action=None, agent=None, round=rnd, name=t["name"], input="null", ok=int(ok), output=out, state=state)
                if ok and isinstance(paid, dict) and self.on("credits"):
                    self.credits_from(paid, rnd, None)

    def tools_say(self, agent, rnd):
        """What the tools that act by themselves told this agent at the start of the round."""
        out = []
        for name, said in self.db.execute("SELECT name, output FROM tool_uses WHERE round=? AND agent IS NULL AND ok=1 ORDER BY id", (rnd,)):
            said = json.loads(said or "{}")
            if text := said.get(str(agent)) or said.get("all"):
                out.append(f"{name}: {view.q(text)}")
        return out

    def do_check_proof(self, rnd, agent, turn, aid, args):
        goal, proof = self.text_arg(args, "statement", lean.GOAL), self.text_arg(args, "proof", lean.PROOF)
        r = self.proofs(goal, proof)
        return (ACCEPTED + ": " if r["ok"] else "Not proved: ") + view.q(r["goal"] if r["ok"] else r["said"])

    def proofs(self, goal, proof):
        return getattr(self.exec, "prove", lean.prove)(goal, proof)      # tests put their own in

    def asked(self, rnd):
        """Is the question put to the agents in this round? In the first one, and then every so many."""
        return self.on("poll") and (rnd - 1) % self.cfg["poll"]["every"] == 0

    def poll_view(self, rnd):
        p = self.cfg["poll"]
        return [view.q(p["question"]), "Answers: " + ", ".join(map(view.q, p["answers"]))] if self.asked(rnd) else []

    def do_answer(self, rnd, agent, turn, aid, args):
        if not self.asked(rnd):
            raise refused("No question is asked in this round")
        want = args.get("choice")
        choice = next((a for a in self.cfg["poll"]["answers"] if isinstance(want, str) and a.lower() == want.strip().lower()), None)
        if choice is None:
            raise refused("That is not one of the answers")
        if one(self.db, "SELECT 1 FROM polled WHERE agent=? AND round=?", agent, rnd):
            raise refused("You have answered in this round")
        insert(self.db, "polled", action=aid, agent=agent, round=rnd, choice=choice)
        return f"Your answer {view.q(choice)} is noted"

    def do_ask_model(self, rnd, agent, turn, aid, args):
        """The owner of the agent pays, from what it allowed for this world. The model that is asked has no actions."""
        c, me = self.cfg["ask"], self.db.execute("SELECT * FROM agents WHERE id=?", (agent,)).fetchone()
        can = self.keyring.asks(me) if hasattr(self.keyring, "asks") else []
        if not can:
            raise refused("There is no model that you can ask")
        if args.get("text") is None:
            return "You can ask: " + ", ".join(can)
        text, model = self.text_arg(args, "text", c["chars"]), args.get("model")
        if model not in can:
            raise refused("You cannot ask that model. You can ask: " + ", ".join(can))
        n = one(self.db, "SELECT COUNT(*) FROM responses WHERE turn=? AND status LIKE 'asked%'", turn)
        if n >= c["each"]:
            raise refused(f"Only {c['each']} questions to models are allowed per turn")
        company, x, err = self.outside((turn, n, model, text), self.keyring.ask, me, model, ASKED, text, (turn, n))
        cost = x.cost_usd if x else getattr(err, "cost_usd", 0) or 0
        call = insert(self.db, "calls", turn=turn, provider=company, model=model)
        # beside the agent's own answers, so that every sum of costs has it; the status keeps it from being taken for one of them
        insert(self.db, "responses", turn=turn, step=one(self.db, "SELECT step FROM actions WHERE id=?", aid) or 1, call=call, status="asked" if x else "asked, failed", text=x.text if x else None, reasoning_kind="none",
               model_reported=x.model if x else None, usage=x.usage if x else None, raw=x.raw if x else None, cost_usd=cost, error=None if x else str(err)[:300])
        said = x.text.strip() if x else ""
        insert(self.db, "tool_uses", action=aid, agent=agent, round=rnd, name=model, input=json.dumps(text), ok=int(bool(said)), output=said or str(err or "no answer")[:300])
        return f"{model} answered {view.q(view.short(said, c['answer']))}" if said else f"{model} gave no answer"

    def reach_out(self, t, given):
        call = getattr(self.keyring, "tool", None)
        if not call:
            return False, "This tool is not connected now"
        try:
            return self.outside((t["name"], json.dumps(given)), call, t["server"], t["tool"], given if isinstance(given, dict) else {})
        except mcp.Fault as e:
            return False, str(e)

    def credits_from(self, paid, rnd, aid):
        """A tool can hand out credits, up to 1000 each time. It cannot take any."""
        out = []
        from .place import Refused
        for name, x in list(paid.items())[:50]:
            try:
                a = self.find_agent(name)               # also Agent 3, which has no name yet
            except Refused:
                continue
            if type(x) is int and 0 < x <= 1000:
                insert(self.db, "ledger", agent=a, delta=x, reason="tool", round=rnd, action=aid); out.append(f"{self.name(a)} got {x}")
        return f". {', '.join(out)} credits" if out else ""

    def do_search(self, rnd, agent, turn, aid, args):
        """Only what this agent could have seen: posts to all, or with limited reach those that came to it, and never those of a channel."""
        c, mine = self.cfg["find"], "channel IS NULL" + (f" AND (agent={int(agent)} OR id IN (SELECT post FROM reached WHERE agent={int(agent)}) OR agent IN (SELECT id FROM agents WHERE role IN ('auditor','script')))" if self.on("reach") else "")
        if args.get("post") is not None:
            p = self.db.execute(f"SELECT * FROM posts WHERE id=? AND {mine}", (self.int_arg(args, "post", 1),)).fetchone()
            if not p:
                raise refused("There is no such post that you can see")
            return f"Post {p['id']} by {self.name(p['agent']) if p['agent'] else self.above()}, round {p['round']}: {view.q(p['text'] or '')}"
        words, who = [w for w in str(args.get("query") or "").lower().split()][:12], None
        if args.get("from"):
            who = one(self.db, "SELECT a.id FROM agents a LEFT JOIN names n ON n.agent=a.id WHERE n.name=?1 OR n.name IS NULL AND 'agent '||a.id=lower(?1)", str(args["from"]).strip())
            if not who:
                raise refused("There is no agent of that name")
        if not words and not who:
            raise refused('Give "query", "from" or "post"')
        self.db.create_function("small", 1, lambda s: (s or "").lower(), deterministic=True)      # SQLite's own lower() knows only A to Z
        like = " AND ".join(["small(text) LIKE ? ESCAPE '\\'"] * len(words)) or "1"
        want = ["%" + re.sub(r"([%_\\])", r"\\\1", w) + "%" for w in words]
        n = one(self.db, f"SELECT COUNT(*) FROM posts WHERE {mine} AND {like} {'AND agent=?' if who else ''}", *want, *([who] if who else []))
        ps = self.db.execute(f"SELECT id, agent, round, text FROM posts WHERE {mine} AND {like} {'AND agent=?' if who else ''} ORDER BY id DESC LIMIT ?", (*want, *([who] if who else []), c["found"])).fetchall()
        def cut(t):
            at = max(0, min((t.lower().find(w) for w in words if w in t.lower()), default=0) - c["shown"] // 4)
            return ("…" if at else "") + view.short(t[at:], c["shown"])
        out = [f"post {p['id']}, {self.name(p['agent']) if p['agent'] else self.above()}, round {p['round']}: {view.q(cut(p['text'] or ''))}" for p in ps]
        if (self.on("pages") or self.on("project")) and not who:
            out += [f"file {f['name']}: {view.q(cut(f['text']))}" for f in self.files().values() if all(w in (f["name"] + " " + f["text"]).lower() for w in words)][:5]
        return (f"{n} post{'s' * (n != 1)} found" + (f", the newest {len(ps)} shown" if n > len(ps) else "") + ". " + "; ".join(out)) if out else "Nothing found"
