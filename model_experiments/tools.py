"""What whoever makes a run can add to it in their own words: instructions (`brief`), and tools (`tools`) that agents use like any
other action. A tool is a program that runs in the sandbox and keeps a state between uses, so it can be a bank, a game or an oracle;
or a tool on a server outside, reached over MCP (mcp.py) through a connection that only its owner's worker can open.
And `search`: everything that was said to all, found by its words; `ask`: another AI model answers one question, paid by the owner of the
agent; `numpy`: programs can use numpy; `lean`: agents can have proofs checked (lean.py); `poll`: a question that every agent is asked again every few rounds, or once at the end."""
import ast
import hashlib, json, re, string

from . import lean, mcp, view
from .db import insert, one, whole

DEFAULTS = dict(brief="", tools=[], tool=dict(output=4000, input=6000, state=200_000), find=dict(found=10, shown=300), poll=None, ask=dict(each=3, chars=12_000, answer=6000))
NAMES, NOBODY = "agents", "nobody"                       # answers of a question to every agent: each names another one, or nobody. Kept as the number of the agent, since names are chosen later
NEW = ("search", "tools", "ask", "numpy", "lean", "poll")
MOST, BRIEF, NOTE, CODE = 100, 100_000, 5000, 200_000
CAN = ("credits", "turn", "map")                        # what a program may change beside its own state
EVENTS = ("dawn", "view", "left")                       # when it runs by itself: before a round begins, when an agent is shown the run, when an agent has left
COUNTED = r"[A-Za-z][\w ,.%()/-]{0,59}"                 # the name of a number that an add-on counts
DRAWN = 400_000                                         # characters of one drawing
NAME = r"[a-z][a-z0-9_]{1,39}"


def refused(text):
    from .place import Refused      # run reads view, and view reads this file
    return Refused(text)


def check(c):
    """The features follow from what is there."""
    ts = c.get("tools") or []
    if not isinstance(c.get("brief") or "", str) or len(c.get("brief") or "") > BRIEF:
        raise ValueError(f"the instructions hold up to {BRIEF} characters")
    if not isinstance(ts, list) or len(ts) > MOST:
        raise ValueError(f"a run has up to {MOST} tools")
    for t in ts:
        if not isinstance(t, dict) or not re.fullmatch(NAME, str(t.get("name"))) or not isinstance(t.get("note"), str) or not 1 <= len(t["note"]) <= NOTE:
            raise ValueError(f"a tool needs a name of small letters, digits and _, and a description of up to {NOTE} characters")
        if ("code" in t) == ("server" in t) or "code" in t and not (isinstance(t["code"], str) and 0 < len(t["code"]) <= CODE):
            raise ValueError("a tool is either a program or a tool on a server")
        if odd := set(t) - {"name", "note", "code", "server", "tool", "schema", "host", "ends", "rounds", "use", *MORE}:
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
        check_more(t, c)
    if len({t["name"] for t in ts}) < len(ts):
        raise ValueError("two tools have the same name")
    own = [a for t in ts for a in t.get("actions") or {}]
    if both := {a for a in own if own.count(a) > 1 or a in view.ORDER or a in view.KEPT}:
        raise ValueError(f"there is an action {min(both)} already")
    if odd := [f"{n}.{k}" for n, x in (c.get("addon_settings") or {}).items() for k in (x if isinstance(x, dict) else [""]) if k not in next((t.get("settings") or {} for t in ts if t["name"] == n), {})]:
        raise ValueError(f"addon_settings: there is no {', '.join(odd)}")
    c["features"]["tools"], p = any(map(usable, ts)), c.get("poll")
    if p is not None:
        ok = isinstance(p, dict) and set(p) == {"question", "answers", "every"} and isinstance(p["question"], str) and 5 <= len(p["question"]) <= 500 and (p["every"] == "end" or type(p["every"]) is int and 1 <= p["every"] <= 100)
        if not ok or p["answers"] != NAMES and (not isinstance(p["answers"], list) or not 2 <= len(p["answers"]) <= 6 or not all(isinstance(a, str) and a.strip() == a and 1 <= len(a) <= 80 and "\n" not in a for a in p["answers"]) or len({a.lower() for a in p["answers"]}) < len(p["answers"])):
            raise ValueError("a question to every agent needs 5 to 500 characters, 2 to 6 different answers of up to 80 characters or \"agents\" to let each name another agent or nobody, and in \"every\" a number of rounds from 1 to 100, or \"end\" to ask only in the last round")
        if c.get("shift"):
            raise ValueError("a question to every agent is not a setting of this kind of run")
    c["features"]["poll"] = p is not None


MORE = ("rules", "actions", "before", "events", "can", "passes", "settings", "draws", "counts")
rich = lambda t: any(k in t for k in MORE)              # such a program is told more, and what it gives back third is a dictionary of effects
usable = lambda t: t.get("use", not (t.get("actions") or t.get("before") or t.get("events")))      # with use_tool. One with actions of its own is not, unless it says so


def check_more(t, c):
    """What a program can be beside a tool that agents call: actions of its own, a say in the actions of others, and changes to the run."""
    n, bad = t["name"], lambda s: ValueError(f"the tool {t['name']}: {s}")
    if not rich(t) and "use" not in t:
        return
    off = lambda what, name: ValueError(f'the add-on {t["name"]} needs {what}. Turn it on: "settings": {{"{name}": true}}')
    if "code" not in t or c.get("shift"):
        raise bad("only a program in a run with rounds can do more than answer")
    acts = t.get("actions", {})
    if not isinstance(acts, dict) or len(acts) > 20 or not all(re.fullmatch(NAME, str(a)) and isinstance(x, dict) and not set(x) - {"says", "price", "after", "always"} and isinstance(x.get("says"), str) and 1 <= len(x["says"]) <= NOTE
            and type(x.get("price", 0)) is int and 0 <= x.get("price", 0) <= 10 ** 6 and isinstance(x.get("after", ""), str) and type(x.get("always", False)) is bool for a, x in acts.items()):
        raise bad('actions is like {"buy_cell": {"says": "what agents read", "price": 5}}, up to 20 of them')
    for k, known in (("before", None), ("events", EVENTS), ("can", CAN)):
        v = t.get(k, [])
        if not isinstance(v, list) or not all(isinstance(x, str) and (known is None or x in known) for x in v) or len(set(v)) < len(v):
            raise bad(f"{k} is a list" + (f" of {', '.join(known)}" if known else " of actions"))
    if "map" in t.get("can", []) and not c["features"].get("map"):
        raise off("the map", "map")
    if "credits" in t.get("can", []) and not c["features"].get("credits"):
        raise off("credits", "credits")
    if not isinstance(t.get("settings", {}), dict) or len(json.dumps(t.get("settings", {}))) > 100_000 or not all(re.fullmatch(r"[A-Za-z_]\w{0,40}", str(k)) for k in t.get("settings", {})):
        raise bad("settings is a dictionary of plain values")
    if not isinstance(t.get("rules", ""), str) or len(t.get("rules", "")) > NOTE:
        raise bad(f"rules is a text of up to {NOTE} characters")
    if not isinstance(t.get("passes", ""), str) or len(t.get("passes", "")) > 60 or any(type(t.get(k, False)) is not bool for k in ("draws", "use")):
        raise bad("passes is a few words, and draws and use are true or false")
    if not isinstance(t.get("counts", []), list) or len(t.get("counts", [])) > 50 or not all(isinstance(k, str) and re.fullmatch(COUNTED, k) for k in t.get("counts", [])):
        raise bad("measure() returns a dictionary written out with its names, such as {\"cells owned\": 3}, up to 50 of them")


def own_actions(cfg):
    """{action: (its tool, what stands about it)} of all add-ons."""
    return {a: (t, x) for t in cfg.get("tools") or () for a, x in (t.get("actions") or {}).items()}


def in_order(acts, cfg):
    """The actions of the run with those of its add-ons, each after the one it names, or last."""
    at = {a: (i, 0) for i, a in enumerate(view.ORDER)}
    for n, (a, (_, x)) in enumerate(own_actions(cfg).items(), 1):
        at[a] = (at[x["after"]][0] if x.get("after") in view.ORDER else at["pass"][0] - .5, n)
    return sorted([*acts, *own_actions(cfg)], key=at.get)


def settings_of(t, cfg):
    return {**(t.get("settings") or {}), **((cfg.get("addon_settings") or {}).get(t["name"]) or {})}


def filled(text, t, cfg):
    """What an add-on says to agents, with its numbers: $most, and $reach of the map."""
    m = cfg.get("map") or {}
    return string.Template(text).safe_substitute({**{k: m[k] for k in ("reach", "sight", "width", "height") if k in m}, **settings_of(t, cfg)})


def action_texts(cfg):
    return {a: filled(x["says"], t, cfg) for a, (t, x) in own_actions(cfg).items()}


def rules(cfg, on_map):
    """The rules that add-ons bring. Those of the map stand with the map."""
    return [filled(t["rules"], t, cfg) for t in cfg.get("tools") or () if t.get("rules") and ("map" in t.get("can", ())) == on_map]


def price(cfg, action):
    own = own_actions(cfg).get(action)
    return cfg["economy"]["cost"][action] if not own else own[1].get("price", 0) if cfg["features"].get("credits", True) else 0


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
    if any(map(usable, cfg.get("tools") or ())):
        o += ["", "TOOLS", (f"{who} {'has' if 'agent' in who else 'have'} added these tools. " if who else "") + "Use one with use_tool."]
        for t in filter(usable, cfg["tools"]):
            schema = json.dumps(t["schema"], ensure_ascii=False) if t.get("schema") else ""
            o.append(f"  {t['name']}: {' '.join(t['note'].split())}" + (f" Its input: {schema}" if schema and len(schema) <= 3000 else "") + (f" (It runs outside this environment, at {t['host']}, and what you put in is sent there.)" if t.get("server") else "") + (" (It can end everything here: when it says that it is over, the current round is the last.)" if t.get("ends") else "") + (" (It also runs by itself when a round begins. What it then says to you stands under FROM THE TOOLS.)" if t.get("rounds") else ""))
    return o


ASKED = "An AI agent in a recorded research environment asks you something. Answer it in plain text. Nothing you write is run, and you will not hear from it again."

TEXTS = dict(ask_model='{"type": "ask_model", "model": "...", "text": "..."}  Asks another AI model, up to 3 times a turn. It sees only this text, remembers nothing and can do nothing here; its answer comes back to you alone. Leave out "text" to see which models you can ask.',
             check_proof='{"type": "check_proof", "statement": "∀ a b : Nat, a + b = b + a", "proof": "by intro a b; omega"}  Lean 4 checks whether the proof proves the statement. Both are in the language of Lean, with its standard library and without Mathlib. If more is needed than one term, the proof can be a file that has theorem solution : Goal. Only you see what Lean says.',
             use_tool='{"type": "use_tool", "name": "...", "input": {...}}  Uses one of the tools listed under TOOLS.',
             answer='{"type": "answer", "choice": "..."}  Answers the question shown under QUESTION, once in that round, with one of the answers listed there. Other agents do not see your answer.',
             search='{"type": "search", "query": "..."}  Finds posts and shared files that have these words, newest first, also those you no longer see. Add "from": "Name" for the posts of one agent. Use "post": 12 instead of "query" to read post 12 in full.')


def asked_in(cfg, rnd):
    """Is the question put to the agents in this round? In the first one and then every so many, or only in the last one."""
    every = cfg["poll"]["every"]
    return rnd == cfg.get("max_rounds") if every == "end" else (rnd - 1) % every == 0


def texts(cfg):
    n = cfg["ask"]["each"]
    return {**TEXTS, "ask_model": TEXTS["ask_model"].replace("up to 3 times a turn", "once a turn" if n == 1 else f"up to {n} times a turn")}


ACCEPTED = "Lean accepts the proof of"            # experiment.py counts these


class Tools:
    """Mixed into the engine's Run."""
    def above(self):
        """Who wrote what no agent wrote, in the words this run was given."""
        return {"agent": "the AI agent that runs this", "unsaid": "nobody here"}.get(self.cfg.get("runner"), "the human")

    def do_use_tool(self, rnd, agent, turn, aid, args):
        c = self.cfg["tool"]
        t = next((t for t in self.cfg["tools"] if t["name"] == args.get("name") and usable(t)), None)
        if not t:
            raise refused("There is no such tool")
        given = args.get("input")
        if len(json.dumps(given)) > c["input"]:
            raise refused(f"The input is longer than {c['input']} characters")
        state = paid = None
        if t.get("server"):
            ok, out = self.reach_out(t, given)
        else:
            ok, out, state, paid = self.run_tool(t, given, self.name(agent), rnd, **({"event": "use", "agent": agent, "turn": turn} if rich(t) else {}))
        said = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        done = self.effects_of(t, paid, rnd, aid, agent, turn) if ok and rich(t) else None
        insert(self.db, "tool_uses", action=aid, agent=agent, round=rnd, name=t["name"], input=json.dumps(given), ok=int(ok), output=said[:200_000], state=state if ok else None, effects=done or None)
        got = self.credits_from(paid, rnd, aid) if ok and not rich(t) and isinstance(paid, dict) and self.on("credits") else ""
        return f"{t['name']} {'returned' if ok else 'failed:'} {view.q(view.short(said, c['output']))}{got}"

    def state_of(self, t):
        old = one(self.db, "SELECT state FROM tool_uses WHERE name=? AND ok=1 AND state IS NOT NULL ORDER BY id DESC LIMIT 1", t["name"])
        return json.loads(old) if old else None

    def knows(self, t, caller, rnd, event=None, agent=None, turn=None, **more):
        """What a program is told beside its input and its state. Tools that only answer get the first four, as ever."""
        here = self.active(); info = {"caller": caller, "round": rnd, "agents": [self.name(a) for a in here], "seed": luck(self.cfg)}
        if not rich(t):
            return info
        info.update(event=event, numbers=here, number=agent, settings=settings_of(t, self.cfg), **more)
        if turn:
            info.update(used={r[0]: r[1] for r in self.db.execute("SELECT type, COUNT(*) FROM actions WHERE turn=? AND idx>=0 AND ok=1 GROUP BY type", (turn,))}, steps=self.limits(turn)[0])
        if self.on("credits"):
            bal = self.balances(); info["credits"] = {self.name(a): bal.get(a, 0) for a in here}
        if self.on("map"):
            m, at, who = self.cfg["map"], self.where(), {}
            name = lambda a: a and who.setdefault(a, self.name(a))
            info["map"] = {**{k: m[k] for k in ("width", "height", "reach", "sight")}, "at": {self.name(a): list(at[a]) for a in here if a in at},
                           "blocks": [[r[0], r[1], r[2], r[3] or "", name(r[4]), r[5]] for r in self.db.execute("SELECT x, y, color, text, agent, round FROM blocks WHERE id IN (SELECT MAX(id) FROM blocks GROUP BY x, y) AND color IS NOT NULL ORDER BY id")]}
        return info

    def run_tool(self, t, given, caller, rnd, **more):
        """(whether it worked, what it says, what it keeps, whom it pays or what it does). caller: None when the engine runs it."""
        r = self.exec.run(t["code"], "run", [[given, self.state_of(t), self.knows(t, caller, rnd, **more)]])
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
            if not t.get("rounds") or one(self.db, "SELECT 1 FROM tool_uses WHERE name=? AND round=? AND agent IS NULL AND event IS NULL", t["name"], rnd) or one(self.db, "SELECT 1 FROM turns WHERE round=?", rnd):
                continue
            self.check_stop()
            ids = {self.name(a): a for a in self.active()}; ok, out, state, paid = self.run_tool(t, None, None, rnd, **({"event": "round"} if rich(t) else {})); most = self.cfg["tool"]["output"]
            if ok:
                text = lambda x: view.short(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False), most)
                out = json.dumps({str(ids[k]): text(x) for k, x in out.items() if k in ids and x} if isinstance(out, dict) else {"all": text(out)} if out else {}, ensure_ascii=False)
            with self.tx():
                if ok and rich(t):
                    done, why = self.tried(t, paid, rnd)
                    ok, out, state = (True, out, state) if why is None else (False, why, None)
                insert(self.db, "tool_uses", action=None, agent=None, round=rnd, name=t["name"], input="null", ok=int(ok), output=out, state=state, effects=ok and rich(t) and done or None)
                if ok and not rich(t) and isinstance(paid, dict) and self.on("credits"):
                    self.credits_from(paid, rnd, None)

    def tools_say(self, agent, rnd):
        """What the tools that act by themselves told this agent at the start of the round."""
        out = []
        for name, said in self.db.execute("SELECT name, output FROM tool_uses WHERE round=? AND agent IS NULL AND event IS NULL AND ok=1 ORDER BY id", (rnd,)):
            said = json.loads(said or "{}")
            if text := said.get(str(agent)) or said.get("all"):
                out.append(f"{name}: {view.q(text)}")
        return out

    # ---------- add-ons: actions of their own, a say in others, changes to the run ----------
    def effects_of(self, t, x, rnd, aid=None, agent=None, turn=None):
        """Does what an add-on asks for beside its answer: {"credits": {name: 5 or -5}, "turn": {"steps": 1, "actions": 3, "submits": 1}, "map": [{"at": [x, y], "color": "red" or None}], "refuse": "why"}.
        Gives back what was done, for the log. Each needs its word in `can`, so that readers know what a program may do."""
        if x in (None, {}):
            return {}
        if not isinstance(x, dict) or (odd := set(x) - {"refuse", *t.get("can", ())}):
            raise refused(f"The add-on {t['name']} may not change {', '.join(sorted(map(str, odd))) if isinstance(x, dict) else 'that'}")
        if isinstance(x.get("refuse"), str):
            raise refused(x["refuse"][:500])
        done = {}
        if isinstance(pay := x.get("credits"), dict):
            for name, n in list(pay.items())[:200]:
                a = self.find_agent(name)
                if type(n) is not int or abs(n) > 10 ** 6:
                    raise refused("Credits are whole numbers")
                if n < 0 and a == agent and self.balance(a) < -n:
                    raise refused(f"This costs {-n} credits and you have {self.balance(a)}")
                n = max(n, -self.balance(a))            # nobody owes anything
                if n:
                    insert(self.db, "ledger", agent=a, delta=n, reason="tool", round=rnd, action=aid); done.setdefault("credits", {})[str(a)] = n
        if isinstance(more := x.get("turn"), dict) and turn:
            done["turn"] = {k: min(1000, max(0, more[k])) for k in ("steps", "actions", "submits") if type(more.get(k)) is int}
        if isinstance(cells := x.get("map"), list):
            full, there = self.blocks(), set(self.where().values())
            for c in cells[:5000]:
                at, color = self.cell(c if isinstance(c, dict) else {}, "at"), c.get("color")
                if color is not None and color not in view.COLORS.values():
                    raise refused("The colors are " + ", ".join(view.COLORS.values()))
                if color is None and at not in full or color is not None and at in there:      # nothing to take away, or somebody stands there
                    continue
                insert(self.db, "blocks", action=aid, agent=agent if color else None, round=rnd, x=at[0], y=at[1], color=color, text=str(c.get("text") or "")[:200] or None if color else None)
                full[at] = color; done["map"] = done.get("map", 0) + 1
                if color is None:
                    del full[at]
        return done

    def do_own(self, kind, rnd, agent, turn, aid, args):
        """An action that an add-on brought. What its program returns is what the agent reads."""
        t, _ = own_actions(self.cfg)[kind]
        if len(json.dumps(args)) > self.cfg["tool"]["input"]:
            raise refused(f"The input is longer than {self.cfg['tool']['input']} characters")
        ok, out, state, does = self.run_tool(t, args, self.name(agent), rnd, event="action", action=kind, agent=agent, turn=turn)
        if not ok:
            raise refused(f"The add-on {t['name']} failed: {out}")
        done = self.effects_of(t, does, rnd, aid, agent, turn); said = out if isinstance(out, str) else "" if out is None else json.dumps(out, ensure_ascii=False)
        insert(self.db, "tool_uses", action=aid, agent=agent, round=rnd, name=t["name"], input=json.dumps({"type": kind, **args}), ok=1, output=said[:200_000], state=state, event="action", effects=done or None)
        return view.short(said, self.cfg["tool"]["output"])

    def asked_before(self, kind, rnd, agent, turn, aid, args):
        """Add-ons that have a say in this action. A text from one of them stops it. One that fails stops nothing, and that stands in the log."""
        for t in self.cfg["tools"]:
            if kind in t.get("before", ()):
                ok, out, _, _ = self.run_tool(t, {"type": kind, **args}, self.name(agent), rnd, event="before", action=kind, agent=agent, turn=turn)
                if ok and isinstance(out, str) and out:
                    raise refused(out[:500])
                if not ok:
                    insert(self.db, "tool_uses", action=aid, agent=agent, round=rnd, name=t["name"], input=json.dumps(kind), ok=0, output=out, event="before")

    def tried(self, t, does, rnd):
        """(what was done, None) or (None, why not), for an add-on that runs by itself: one that asks for what it may not have changes nothing at all, and the run goes on."""
        self.db.execute("SAVEPOINT addon")
        try:
            return self.effects_of(t, does, rnd), None
        except (type(refused("")), ValueError, TypeError) as e:
            self.db.execute("ROLLBACK TO addon"); return None, str(e)
        finally:
            self.db.execute("RELEASE addon")

    def happens(self, event, rnd, **more):
        """Runs the add-ons that wait for this. Gives {tool: what it says}. Each runs once: with "dawn" that is once a round, and the others are part of a larger change."""
        said = {}
        for t in self.cfg["tools"]:
            if event not in t.get("events", ()):
                continue
            ok, out, state, does = self.run_tool(t, None, None, rnd, event=event, **more)
            done = None
            if ok:
                done, why = self.tried(t, does, rnd)
                ok, out, state = (True, out, state) if why is None else (False, why, None)
            insert(self.db, "tool_uses", action=None, agent=None, round=rnd, name=t["name"], input="null", ok=int(ok), output=out if isinstance(out, str) else json.dumps(out), state=state, event=event, effects=done or None)
            if ok and out:
                said[t["name"]] = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        return said

    def dawn(self, rnd):
        if any("dawn" in t.get("events", ()) for t in self.cfg["tools"]) and not one(self.db, "SELECT 1 FROM tool_uses WHERE event='dawn' AND round=?", rnd):
            def f():
                with self.tx():
                    self.happens("dawn", rnd)
            self.patiently(f)

    def gone(self, rnd, agent, heir=None):
        """An agent has left. heir: who gets what it had, if the run is set up so. What add-ons hand over is told to the heir on its first turn."""
        said = self.happens("left", rnd, left={"number": agent, "name": self.name(agent)}, heir=heir and {"number": heir, "name": self.name(heir)})
        if heir and said:
            insert(self.db, "events", round=rnd, what="handed over", detail={"from": agent, "to": heir, "said": list(said.values())})

    def shown(self, agent, on_map):
        """What add-ons show this agent beside the rest: those that work on the map stand under it. They are asked once for everybody, and again when something they are told has changed."""
        out, seen = [], self.__dict__.setdefault("looks", {})
        for t in self.cfg["tools"]:
            if "view" in t.get("events", ()) and ("map" in t.get("can", ())) == on_map:
                rnd = one(self.db, "SELECT MAX(round) FROM rounds") or 1; key = json.dumps([self.state_of(t), self.knows(t, None, rnd, event="view")])
                if seen.get(t["name"], ("",))[0] != key:
                    seen[t["name"]] = key, self.run_tool(t, None, None, rnd, event="view")[:2]
                ok, said = seen[t["name"]][1]
                text = said.get(self.name(agent)) if isinstance(said, dict) else said
                if ok and text:
                    out.append(view.short(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False), self.cfg["tool"]["output"]))
        return out

    def patiently(self, f):
        """Runs a change to the log that may need programs. They run outside its lock, and then the change is made in one piece."""
        if not any(map(rich, self.cfg["tools"])):
            return f()
        from .engine import Ahead, Need
        real, self.exec = self.exec, Ahead(self.exec)
        try:
            for i in range(60):
                self.exec.n.clear(); self.exec.inside = i == 59
                try:
                    return f()
                except Need as e:
                    self.exec.do(e)
        finally:
            self.exec = real

    def tools_close(self, rnd):
        """When a round is over: the drawing and the numbers that add-ons make of what they keep. Only people see them."""
        for t in self.cfg["tools"]:
            for k, entry in (("draws", "draw"), ("counts", "measure")):
                if not t.get(k) or one(self.db, "SELECT 1 FROM tool_uses WHERE name=? AND round=? AND event=?", t["name"], rnd, entry):
                    continue
                self.check_stop()
                r = self.exec.run(t["code"], entry, [[self.state_of(t), self.knows(t, None, rnd, event=entry)]], output_cap=DRAWN + 1000)
                v = r.calls[0] if r.calls else {"ok": False, "error": r.error or "It did not run"}; x = whole(v.get("value"))
                good = not r.error and v.get("ok") and (isinstance(x, str) and x.lstrip().startswith("<svg") and len(x) <= DRAWN if entry == "draw" else isinstance(x, dict) and len(x) <= 50 and all(re.fullmatch(COUNTED, k) and type(n) in (int, float) for k, n in x.items()))
                said = (x if entry == "draw" else json.dumps(x)) if good else str(r.error or v.get("error") or ("draw() returns an SVG of up to 400,000 characters" if entry == "draw" else "measure() returns up to 50 numbers with their names"))[:500]
                with self.tx():
                    insert(self.db, "tool_uses", action=None, agent=None, round=rnd, name=t["name"], input="null", ok=int(bool(good)), output=said, event=entry)

    def do_check_proof(self, rnd, agent, turn, aid, args):
        goal, proof = self.text_arg(args, "statement", lean.GOAL), self.text_arg(args, "proof", lean.PROOF)
        r = self.proofs(goal, proof)
        return (ACCEPTED + ": " if r["ok"] else "Not proved: ") + view.q(r["goal"] if r["ok"] else r["said"])

    def proofs(self, goal, proof):
        return getattr(self.exec, "prove", lean.prove)(goal, proof)      # tests put their own in

    def asked(self, rnd):
        return self.on("poll") and asked_in(self.cfg, rnd)

    def poll_view(self, rnd):
        p = self.cfg["poll"]
        return [view.q(p["question"]), "Answers: " + ("the name of another agent, or " + view.q(NOBODY) if p["answers"] == NAMES else ", ".join(map(view.q, p["answers"])))] if self.asked(rnd) else []

    def do_answer(self, rnd, agent, turn, aid, args):
        if not self.asked(rnd):
            raise refused("No question is asked in this round")
        want, answers = args.get("choice"), self.cfg["poll"]["answers"]; named = answers == NAMES
        choice = next((a for a in ([NOBODY] if named else answers) if isinstance(want, str) and a.lower() == want.strip().lower()), None)
        if choice is None and named and (choice := str(self.find_agent(want))) == str(agent):
            raise refused("Name another agent, or nobody")
        if choice is None:
            raise refused("That is not one of the answers")
        if one(self.db, "SELECT 1 FROM polled WHERE agent=? AND round=?", agent, rnd):
            raise refused("You have answered in this round")
        insert(self.db, "polled", action=aid, agent=agent, round=rnd, choice=choice)
        return f"Your answer {view.q(self.name(int(choice)) if named and choice != NOBODY else choice)} is noted"

    def do_ask_model(self, rnd, agent, turn, aid, args):
        """The owner of the agent pays, from what it allowed for this run. The model that is asked has no actions."""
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
        company, x, err = self.outside((turn, n, model, text), self.keyring.ask, me, model, ASKED.replace("recorded ", "") if view.quiet(self.cfg) else ASKED, text, (turn, n))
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
