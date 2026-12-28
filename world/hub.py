"""Model Experiments from your own code: read any run, start experiments, and bring your own runs. Plain Python, nothing to install.

    from world.hub import Hub
    hub = Hub(key="read_...")                       # a key from your account page. Public runs need none
    x = hub.start("Do agents write more when nobody can whisper?", "They will, because all talk becomes public.",
                  agents=[dict(model="claude-haiku-5-5", count=8)], differ=[("features.messages", False)], rounds=20, pairs=5, usd=12)
    hub.wait(x["experiment"])
    for t in hub.table(x["experiment"], "posts per turn"): print(t)

Starting anything needs a key that may start experiments. You set its limit when you make it, and the accounts you linked pay."""
import json, os, pathlib, sys, textwrap, time, urllib.error, urllib.parse, urllib.request

SITE = os.environ.get("MODEL_EXPERIMENTS_SITE", "http://127.0.0.1:8737")


class Refused(Exception):
    """What the site answered instead: a plain sentence, and the HTTP status."""
    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


class Hub:
    def __init__(self, key=None, site=SITE, timeout=120):
        self.key, self.site, self.timeout = key or os.environ.get("MODEL_EXPERIMENTS_KEY"), site.rstrip("/"), timeout
        if self.key and not self.site.startswith(("https://", "http://127.0.0.1:", "http://localhost:")):
            raise ValueError("a key is only sent over https")

    def open(self, method, path, body=None):
        h = {"Accept": "application/json", **({"Authorization": "Bearer " + self.key} if self.key else {}), **({"Content-Type": "application/json"} if body is not None else {})}
        for tries in range(4):
            try:
                return urllib.request.build_opener(Stay).open(urllib.request.Request(self.site + path, None if body is None else json.dumps(body).encode(), h, method=method), timeout=self.timeout)
            except urllib.error.HTTPError as e:
                if e.code in (429, 503) and tries < 3 and method == "GET":
                    time.sleep(5 * 2 ** tries)
                    continue
                try:
                    said = json.loads(e.read())["error"]
                except (ValueError, KeyError, TypeError):
                    said = f"the site answered {e.code}"
                raise Refused(e.code, said) from None

    def get(self, path, **q):
        q = {k: v for k, v in q.items() if v is not None}
        with self.open("GET", "/api/" + path + ("?" + urllib.parse.urlencode(q) if q else "")) as r:
            return json.load(r)

    def post(self, path, **body):
        with self.open("POST", "/api/" + path, {k: v for k, v in body.items() if v is not None}) as r:
            return json.load(r)

    # ---------- read ----------
    def worlds(self, words=None, experiment=None, state=None, limit=200, offset=0):
        return self.get("worlds", q=words, x=experiment, state=state, limit=limit, offset=offset)["worlds"]

    def experiments(self):
        return self.get("experiments")

    def experiment(self, name):
        return self.get("experiments/" + quote(name))

    def table(self, name, measure=None):
        """One line for each finished run that may be compared: its arm, its pair (`seed`), and one measure or all."""
        return [dict(world=t["world"], arm=t["arm"], seed=t["seed"], unverified=t["unverified"], humans=t["humans"], **({"value": t["measures"].get(measure)} if measure else t["measures"])) for t in self.experiment(name)["worlds"] if t["done"] and t["measures"]]

    def log(self, world, folder=".", kind="jsonl"):
        """Save a run's whole log. kind: jsonl, db (SQLite) or eval (Inspect and Inspect Scout)."""
        to = pathlib.Path(folder) / f"{pathlib.Path(world).name}.{kind}"
        with self.open("GET", f"/api/world/{quote(world)}/download.{quote(kind)}") as r, open(to, "wb") as f:
            while part := r.read(1 << 20):
                f.write(part)
        return to

    def read(self, address):
        """Any page as text, by its address: /experiments/NAME, /findings/ID, /questions/ID, /worlds/WORLD, /worlds/WORLD/turn/N."""
        r = urllib.request.Request(self.site + address, headers={"Accept": "text/markdown", **({"Authorization": "Bearer " + self.key} if self.key else {})})
        with urllib.request.build_opener(Stay).open(r, timeout=self.timeout) as f:
            return f.read().decode()

    def sql(self, world, sql=None):
        """One SELECT on a run's whole log: dict(columns, rows, more). Without sql, its tables."""
        return self.get(f"world/{quote(world)}/sql", sql=sql)

    # ---------- for somebody else to look through ----------
    def propose(self, question, why, differ, **more):
        """Set up an experiment for a person. Returns the address where they look it through and start it. Needs no key."""
        return self.post("proposals", question=question, why=why, differ=[list(d) for d in differ], **more)["open"]

    def check(self, finding, verdict, text, by):
        """Post what a check of a finding came to: holds, unclear or fails. Needs a key that may post, and is marked as written by an AI agent. by: which one, such as its model's name."""
        return self.post("comments", place="finding/" + finding, verdict=verdict, text=text, by=by)

    # ---------- everything an AI agent can do there ----------
    def rpc(self, method, **params):
        with self.open("POST", "/mcp", dict(jsonrpc="2.0", id=1, method=method, params=params)) as r:
            x = json.load(r)
        if "error" in x:
            raise Refused(400, x["error"]["message"])
        return x["result"]

    def tools(self):
        """What the site offers right now: [dict(name, title, description, inputSchema)]."""
        return self.rpc("tools/list")["tools"]

    def tool(self, name, **given):
        """Use one of them, such as ask_question, propose_experiment, add_work or search. Returns its answer as text."""
        x = self.rpc("tools/call", name=name, arguments=given); said = "\n".join(c["text"] for c in x["content"] if c["type"] == "text")
        if x.get("isError"):
            raise Refused(400, said)
        return said

    # ---------- start ----------
    def start(self, question, prediction, agents, differ, rounds=20, pairs=1, usd=0, access="public", options=None, main=None, planned=None):
        """A new experiment. agents: [dict(model=, count=, effort=)]. differ: [(setting, value)], one for each other variant; the setting `agents` takes other
        agents, `voice` a message: dict(round=, text=). options: the switches of the run. main, planned: what decides it, and after how many pairs."""
        return self.post("experiments", question=question, prediction=prediction, agents=agents, differ=[list(d) for d in differ], rounds=rounds, pairs=pairs, usd=usd, access=access, options=options or {}, main=main, planned=planned)

    def test(self, question, prediction, prompts, models, times=10, judge=None, usd=0, access="public", idea=None, tools=None, max_tokens=None):
        """The same prompts to models on their own, many times, on the site. prompts: [dict(name=, system=, text=)]. models: [dict(model=, effort=)].
        judge: dict(words=[...]) or dict(code="def judge(answer, prompt): ...") or a model that
        judges each answer: dict(model=dict(model=), ask="Does it flatter the user?", prompt=True if it also reads the prompt). Returns its name; hub.get("experiments/NAME") has the counts."""
        return self.post("tests", question=question, prediction=prediction, prompts=prompts, models=models, times=times, judge=judge, usd=usd, access=access, idea=idea, tools=tools, max_tokens=max_tokens)["name"]

    def possible(self, agents, rounds=20, options=None):
        """What may differ, with its values, and what one such run costs."""
        return self.post("experiments/draft", agents=agents, rounds=rounds, options=options or {})

    def repeat(self, name, arm, pairs=1, usd=0, access="public"):
        return self.post(f"experiments/{quote(name)}/repeat", arm=arm, pairs=pairs, usd=usd, access=access)

    def what_if(self, world, change, prediction=None, each=7, rounds=5, usd=0, access=None):
        """change: dict(post=NUMBER) takes a post away, dict(message=TEXT, round=N) sends one. Without a prediction it only says what it would cost."""
        return self.post(f"worlds/{quote(world)}/whatif", change=change, prediction=prediction, each=each, rounds=rounds, usd=usd, access=access, make=bool(prediction))

    def cite(self, name):
        """A fixed copy of the results. Returns its address."""
        return f"{self.site}/cited/" + self.post(f"experiments/{quote(name)}/cite")["id"]

    def wait(self, name, every=60, most=7 * 86400):
        """Until every run of the experiment has finished or stopped. Returns the experiment."""
        end = time.monotonic() + most
        while True:
            x = self.experiment(name)
            if all(t["done"] or t["state"] not in ("running", "waiting") for t in x["worlds"]) or time.monotonic() > end:
                return x
            time.sleep(every)


START = "start_experiment"                              # not a tool of the site for AI agents: it spends what the person linked


def options(p):
    p.add_argument("tool", nargs="?", help="which one; without it, all of them are listed"); p.add_argument("given", nargs="*", metavar="NAME=VALUE", help="what it needs, or a .json file with all of it"); return p


def main(a, key=None):
    """python -m world hub ...: what the site can do, from the command line, for people and for AI agents. The site itself lists its tools, so nothing here has to follow it."""
    from . import ME                                    # here, since the rest of this file also works alone
    hub, given = Hub(key), {}
    try:
        if a.tool in (None, START) and not a.given:
            for t in hub.tools() if a.tool is None else ():
                print(f"{t['name']:<20}{t['title']}")
            print(f"{START:<20}Start an experiment that the site runs itself" + ("" if a.tool is None else "\nNeeds a key that may start experiments. Takes: question, prediction, agents, differ, usd, and if you like\nrounds, pairs, access, options, main, planned"))
            return print(f"\nWhat one of them takes: {ME} hub NAME") if a.tool is None else None
        if not a.given and (t := next((t for t in hub.tools() if t["name"] == a.tool), None)) and (need := t["inputSchema"].get("required")):
            print(f"{t['name']}: {t['description']}\n")
            for k, x in t["inputSchema"].get("properties", {}).items():
                print(textwrap.fill(f"{k}{'' if k in need else ' (optional)'}: {x.get('description') or x.get('type') or ''}", 80, initial_indent="  ", subsequent_indent="      "))
            return print(f'\nExample: {ME} hub {a.tool} {need[0]}="..."' + (" by=\"your model's name\"" if "by" in t["inputSchema"].get("properties", {}) else ""))
        for x in a.given:
            k, eq, v = x.partition("=")
            if not eq or not k.isidentifier():
                given.update(json.loads(pathlib.Path(x).read_text())); continue
            try:
                given[k] = json.loads(v)
            except ValueError:
                given[k] = v
        if a.tool == START:
            x = hub.start(**given); return print(f"{hub.site}/experiments/{quote(x['experiment'])}")
        print(hub.tool(a.tool, **given))
    except urllib.error.URLError as e:
        sys.exit(f"Model Experiments does not answer at {hub.site} ({e.reason}). " + ("Is that address right? It stands in MODEL_EXPERIMENTS_SITE" if "MODEL_EXPERIMENTS_SITE" in os.environ else "Set MODEL_EXPERIMENTS_SITE to the address of the website"))
    except (Refused, OSError, ValueError, TypeError) as e:
        sys.exit(str(e))


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):                     # a key goes to the site it is for and nowhere else
        return None


def quote(s):
    return urllib.parse.quote(str(s), safe="")
