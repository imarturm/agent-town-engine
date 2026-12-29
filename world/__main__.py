"""python -m world <command>: agent runs on your own computer. This is the whole command line of the open engine."""
import argparse, contextlib, hashlib, json, os, re, shutil, signal, sys, time, urllib.parse

from . import INSTALLED, ME, addon, engine, hub, models, program, providers, remote, sandbox, stream, terminal, trial, wealth
from .db import adopt, connect, export, insert
from . import connect as connect_
from .engine import Stopped, open_world, run_dir


class Local(remote.ChatAPI):
    """Open models behind any program with the usual chat address, such as Ollama, LM Studio, vLLM, SGLang or llama.cpp, on this computer or another.
    MODEL_EXPERIMENTS_LOCAL_MODEL is its address, and MODEL_EXPERIMENTS_LOCAL_KEY its key if it wants one. There can be any number of servers more, each with a name
    (python -m world servers add NAME ADDRESS): "llama-3.3-70b@big" is the model llama-3.3-70b on the server big."""
    id, label, real_money, shortest = "local", "This computer", False, 1
    ASK = {"temperature", "top_p", "top_k", "min_p", "seed", "stop", "presence_penalty", "frequency_penalty", "repetition_penalty", "logit_bias"}      # sent on as they are
    takes = ASK | {"effort", "max_tokens", "extra"}
    OURS = {"model", "messages", "stream", "n", "tools", "functions", "max_tokens"}

    def __init__(self, cfg):
        self._base, self.full = os.environ.get("MODEL_EXPERIMENTS_LOCAL_MODEL", "http://127.0.0.1:11434/v1").rstrip("/"), set()
        self._http = remote.httpx2.Client(trust_env=False, timeout=remote.httpx2.Timeout(1800, connect=10), limits=remote.httpx2.Limits(max_connections=None))
        self.more = {k: (v, Local.at(self, v)) for k, v in servers().items()}

    def at(self, x):
        o = object.__new__(Local); o.__dict__.update(self.__dict__, _base=x["url"].rstrip("/"), full=set(), more={}); return o

    def complete(self, model, settings, system, prompt, meta=None):
        name, _, on = model.rpartition("@")
        if name and on in self.more:
            x, there = self.more[on]; return there.ask(name, {**x.get("settings", {}), **settings}, system, prompt, os.environ.get(x.get("key_env") or "") or "EMPTY", on)
        return self.ask(model, settings, system, prompt, os.environ.get("MODEL_EXPERIMENTS_LOCAL_KEY") or "this-computer", None)

    def ask(self, model, settings, system, prompt, key, on):
        body = {"model": model, **{k: v for k, v in settings.items() if k in self.ASK}, **({"reasoning_effort": settings["effort"]} if settings.get("effort") else {}), **{k: v for k, v in (settings.get("extra") or {}).items() if k not in self.OURS},
                "messages": [*([{"role": "system", "content": system}] if system else []), *({"role": b["role"], "content": b["content"]} for b in settings.get("before") or ()), {"role": "user", "content": prompt}]}
        most = min(settings.get("max_tokens", remote.MAX_TOKENS), remote.MOST_TOKENS)
        for again in (False, True):
            try:                                        # a small model has no room for a long answer: then the server says how much is left
                r = self._send("POST", self.path, body if model in self.full else {**body, "max_tokens": most}, 0, remote.Secret(key)); break
            except providers.LimitReached as e:
                if again or model in self.full or not re.search(r"max_(completion_)?tokens|context|too long|maximum.*length", str(e), re.I):
                    raise
                self.full.add(model)
        try:
            text, think, usage, stop = self.read(r)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            raise remote.fail(providers.Down, "This computer: unreadable answer")
        text, more = providers.apart(text)                # many open models write their thinking into the answer. It goes into the log as that, and is not shown to them again as something they said
        think = think or (r["choices"][0]["message"].get("reasoning") or "") or more
        return providers.Response(text, think, "raw" if think else "none", str(r.get("model") or model) + (f"@{on}" if on else ""), {**usage, "stop_reason": stop}, 0.0, "")


def servers(new=None):
    """{name: {url, key_env, settings}}: people's own model servers. A key itself is never written down, only the name of the variable that holds it."""
    f = engine.DATA / "servers.json"
    if new is not None:
        f.parent.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps(new, indent=1))
    return json.loads(f.read_text()) if f.exists() else {}


def my_servers(a):
    have = servers()
    if a.do == "add":
        if not a.name or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,30}", a.name) or not a.url or not re.fullmatch(r"https?://(?![^/]*@)[^\s\"'<>]{3,300}", a.url):
            sys.exit("Give it a short name and its address, such as: servers add big http://10.0.0.4:8000/v1")
        try:
            more = json.loads(a.settings) if a.settings else {}
        except ValueError:
            more = None
        if not isinstance(more, dict):
            sys.exit('--settings is a JSON object, such as {"temperature": 0, "extra": {"chat_template_kwargs": {"enable_thinking": false}}}')
        have = servers({**have, a.name: {"url": a.url, **({"key_env": a.key_env} if a.key_env else {}), **({"settings": more} if more else {})}})
    elif a.do == "remove":
        if a.name not in have:
            sys.exit("There is no such server")
        have = servers({k: v for k, v in have.items() if k != a.name})
    for k, v in have.items():                           # which models are there, asked for free
        try:
            o = Local({}).more[k][1]; ms = sorted(o.listed(o._send("GET", "/models", None, 0, remote.Secret(os.environ.get(v.get("key_env") or "") or "EMPTY")))); said = ", ".join(f"{m}@{k}" for m in ms[:8]) + (f" and {len(ms) - 8} more" if len(ms) > 8 else "")
        except (providers.Down, providers.LimitReached) as e:
            said = f"does not answer now ({e})"
        print(f"{k}  {v['url']}  {said}")
    if not have:
        print("No servers yet. Add one: servers add NAME http://ADDRESS:8000/v1")


class Azure(remote.OpenAIAPI):
    """OpenAI's models in one's own Azure account. Azure calls a model by the name of its deployment, which is the model's own name unless
    AZURE_OPENAI_DEPLOYMENTS says otherwise: "gpt-6.2-sol=my-deployment, ..."."""
    id, env = "azure", "AZURE_OPENAI_API_KEY"

    def __init__(self, cfg, key=None, _base=None):
        at = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip().rstrip("/").removesuffix("/openai/v1")
        if not _base and not re.fullmatch(r"https://[a-z0-9-]+\.(openai\.azure\.com|services\.ai\.azure\.com|cognitiveservices\.azure\.com)", at, re.I):
            raise ValueError("set AZURE_OPENAI_ENDPOINT to the address of your resource, such as https://my-resource.openai.azure.com")
        self.names = dict((x.strip() for x in d.split("=", 1)) for d in os.environ.get("AZURE_OPENAI_DEPLOYMENTS", "").split(",") if "=" in d)
        super().__init__(cfg, key, _base or at + "/openai/v1")

    def auth(self, key):
        return {"api-key": key}

    def body(self, model, effort, most, system, prompt):
        b = super().body(model, effort, most, system, prompt)
        b.pop("prompt_cache_options", None); b["input"][0]["content"][0].pop("prompt_cache_breakpoint", None)      # not named in Azure's own reference
        return {**b, "model": self.names.get(model, model)}


class Bedrock(remote.KeyedAPI):
    """Models in one's own Amazon account, through Bedrock's Converse call, which is the same for every maker. Claude models go by their usual names.
    Any other needs its price, so that the limit holds: MODEL_EXPERIMENTS_BEDROCK_MODELS="qwen.qwen3-32b-v1:0=0.15/0.60, ..." in US dollars for a million
    tokens in and out. MODEL_EXPERIMENTS_BEDROCK_PREFIX keeps Claude in one part of the world (us, eu, jp, au), for a tenth more."""
    id, env, longest = "bedrock", "AWS_BEARER_TOKEN_BEDROCK", 8000      # keys that last for hours are long
    DATED = {"claude-opus-4-6": "-v1", "claude-haiku-4-5": "-20251001-v1:0", "claude-opus-4-5": "-20251101-v1:0"}
    STOPS = dict(content_filtered="refusal", guardrail_intervened="refusal", malformed_model_output="failed", malformed_tool_use="failed")

    def __init__(self, cfg, key=None, _base=None):
        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
        self.near = os.environ.get("MODEL_EXPERIMENTS_BEDROCK_PREFIX") or "global"
        if not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", region) or self.near not in ("global", "us", "eu", "jp", "au"):
            raise ValueError("AWS_REGION must be a region such as us-east-1, and MODEL_EXPERIMENTS_BEDROCK_PREFIX one of global, us, eu, jp, au")
        for m, a, b in prices(os.environ.get("MODEL_EXPERIMENTS_BEDROCK_MODELS", "")):
            models.CATALOG["bedrock"]["models"][m] = {**models._free(m, m), "in": a, "out": b, "cache_read": a, "cache_write": a}
        super().__init__(cfg, key, _base or f"https://bedrock-runtime.{region}.amazonaws.com")

    def where(self, model):
        name = f"{self.near}.anthropic.{model}{self.DATED.get(model, '')}" if model in models.CATALOG["anthropic"]["models"] else model
        return f"/model/{urllib.parse.quote(name, safe='')}/converse"

    def body(self, model, effort, most, system, prompt):
        claude = model in models.CATALOG["anthropic"]["models"]
        old = claude and models.find(self.id, model).get("budget")
        more = {"thinking": {"type": "enabled", "budget_tokens": max(1024, most // 2)} if old else {"type": "adaptive", "display": "summarized"}, **({"output_config": {"effort": effort}} if effort else {})} if claude else None
        return {"system": [{"text": system}, *([self.KEEP] if claude else [])], "messages": [{"role": "user", "content": [{"text": prompt}]}], "inferenceConfig": {"maxTokens": most}, **({"additionalModelRequestFields": more} if more else {})}

    KEEP = {"cachePoint": {"type": "default"}}

    def keep(self, body, prompt, model):
        if model in models.CATALOG["anthropic"]["models"] and (parts := remote.blocks(prompt)):
            body["messages"][-1]["content"] = [*({"text": b["text"]} for b in parts), self.KEEP]

    def earlier(self, body, before):
        body["messages"][:0] = [{"role": b["role"], "content": remote.back(b, "output", "message", "content") or [{"text": b["content"]}]} for b in before]

    def read(self, r):
        parts, u = r["output"]["message"]["content"], r["usage"]
        return ("".join(c["text"] for c in parts if "text" in c), "\n\n".join(t for c in parts if (t := ((c.get("reasoningContent") or {}).get("reasoningText") or {}).get("text"))),
                {"input_tokens": u["inputTokens"], "cache_read_input_tokens": u.get("cacheReadInputTokens") or 0, "cache_creation_input_tokens": u.get("cacheWriteInputTokens") or 0, "output_tokens": u["outputTokens"]}, self.STOPS.get(r["stopReason"], r["stopReason"]))

    def price(self, model, usage, reply):
        return super().price(model, usage, reply) * (1 if self.near == "global" else 1.1)

    def judge(self, status, err, reply=None):
        said = str((reply or {}).get("message") or (reply or {}).get("Message") or "")[:300]
        return (providers.Down if status in (408, 424) or status >= 500 else providers.LimitReached, f"Amazon Bedrock {status}: {said}") if said and status not in (401, 403) else None


def prices(s):
    """[(model, dollars in, dollars out)]"""
    out = []
    for x in filter(None, map(str.strip, s.split(","))):
        m = re.fullmatch(r"([\w.:/-]+)\s*=\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", x)
        if not m or not float(m[3]):
            raise ValueError("MODEL_EXPERIMENTS_BEDROCK_MODELS takes MODEL=DOLLARS IN/DOLLARS OUT for a million tokens, with commas between models")
        out.append((m[1], float(m[2]), float(m[3])))
    return out


models.CATALOG["bedrock"] = {"label": "Amazon Bedrock", "models": dict(models.CATALOG["anthropic"]["models"])}
models.CATALOG["azure"] = {**models.CATALOG["openai"], "label": "Azure OpenAI"}      # here alone: the site takes OpenAI's own keys
remote.PROVIDERS.update(local=Local, azure=Azure, bedrock=Bedrock)


def what_if(a):
    """Both sides share one past, word for word, and are then compared like the arms of an experiment. Run it again to go on or to see the table."""
    from . import experiment, whatif
    whatif.CAN.update(models.CATALOG, ("local",))
    change = {"post": a.without_post} if a.without_post is not None else {"message": a.message, "round": a.round}
    try:
        if not 1 <= a.each <= 50:
            raise ValueError("--each takes 1 to 50 futures on each side")
        plan = whatif.look(a.name, change, a.rounds)
    except ValueError as e:
        sys.exit(str(e)[0].upper() + str(e)[1:])
    file = engine.DATA / "experiments" / f"whatif-{hashlib.sha256(json.dumps([a.name, change, a.rounds, a.each]).encode()).hexdigest()[:10]}.json"
    if file.exists():
        spec = json.loads(file.read_text())
    else:
        paid = sorted({x["provider"] for x in plan["agents"]} - {"mock", "local", whatif.PLAN}); caps = dict(plan["old"]["caps"]["usd"])
        if paid:
            db = connect(run_dir(a.name) / "world.db", readonly=True)
            spent = dict(db.execute("SELECT c.provider, SUM(r.cost_usd) FROM responses r JOIN calls c ON c.id=r.call JOIN turns t ON t.id=r.turn WHERE t.round<? GROUP BY 1", (plan["round"],)).fetchall()); db.close()
            guess = 2 * a.each * whatif.price(plan, [(x["provider"], x["model"]) for x in plan["agents"]])
            if a.usd < guess:
                sys.exit(f"This should cost about ${guess:.2f}. Allow it with --usd, or nothing starts")
            caps.update({p: (spent.get(p) or 0) + a.usd / (2 * a.each) / len(paid) for p in paid})      # the shared past counts as spent in every branch
        same, other = (whatif.config(a.name, plan, change, x) for x in (False, True))
        base = {k: v for k, v in same.items() if k not in ("seed", "branch", "max_rounds", "voice")}; base["caps"] = {**base["caps"], "usd": caps}
        arms = {side: {"branch": c["branch"], **({"voice": c["voice"]} if c.get("voice") else {})} for side, c in zip(whatif.SIDES, (same, other))}
        spec = dict(name=file.stem, question=f"What if {plan['says']}?", prediction=a.prediction or "Nothing was written down beforehand.", rounds=plan["last"], world=same["seed"], seeds=list(range(1, a.each + 1)), base=base, arms=arms)
        worlds = experiment.configs(spec); who = {x["id"]: x["provider"] for x in plan["agents"]}
        try:
            for n, c in worlds.items():
                engine.World(n, c).db.close()
            whatif.split(a.name, plan, change, list(worlds), lambda x: (who[x["id"]], None, None))
        except BaseException:                           # nothing has run: take back what is half made
            for n in worlds:
                shutil.rmtree(run_dir(n), ignore_errors=True)
            raise
        file.parent.mkdir(parents=True, exist_ok=True); file.write_text(json.dumps(spec, indent=2))
    print(f"{spec['question']}\n{2 * a.each} runs go on from the start of round {plan['round']} to the end of round {plan['last']}, about {2 * a.each * plan['calls']} model calls in all."
          + (f"\n{plan['met']} of {len(plan['agents'])} agents had already met the post in its own round, and remember it on both sides." if plan["met"] else ""), flush=True)
    to = sent(a, experiment.configs(spec)); print(flush=True); failed = started(spec, a.at_once, to); print("\n" + experiment.table(spec)); broken(failed)
    terminal.after((f"read {spec['name']} --all", "every measure"), (f"read {next(iter(experiment.configs(spec)))}", "what happened in one of the runs"))


def started(spec, at_once, to):
    from . import experiment
    if os.path.basename(__file__) == "local.py":
        experiment.MAIN = "world.local"
    return experiment.start(spec, at_once, to)


def broken(failed):
    if failed:
        print(f"\n{terminal.many(len(failed), 'run')} did not get to the end. The first said: {next(iter(failed.values()))}\nThe same command goes on where they stopped."); sys.exit(1)


def sent(a, runs):
    """Where the runs of one experiment go, said once before they start, as words for the command of each."""
    to = stream.wanted(a)
    if to == "local":
        print("These runs stay on this computer.", flush=True); return ["--local"]
    why = stream.hush({(x["provider"], x["model"]) for c in runs.values() for x in c["agents"]}, f"After the end: {ME} publish NAME")
    print(f"Not sent: {why}" if why else f"Shown at {stream.SITE} while they run, " + ("to everyone." if to == "public" else "only to you until you publish them."), flush=True)
    return ["--" + to]


@contextlib.contextmanager
def mistakes(*more):
    """What the person at the keyboard got wrong is said in one sentence, without the inside of the program. more: other faults that are theirs here."""
    try:
        yield
    except (FileNotFoundError, IsADirectoryError, PermissionError) as e:
        sys.exit(program.fault(e) + (f"\nThis puts the examples here: {ME} examples" if INSTALLED and str(e.filename).startswith("examples/") else ""))
    except json.JSONDecodeError as e:
        sys.exit(f"The file is not valid JSON: {e.msg} in line {e.lineno}, column {e.colno}")
    except more as e:
        sys.exit(f"{str(e)[:1].upper()}{str(e)[1:]}")
    except sandbox.SandboxUnavailable as e:
        sys.exit(f"Agents' programs run only in the sandbox, and it is not there. Is Docker installed and running? {e}")


def rounds(x):
    if not re.fullmatch(r"[1-9]\d{0,8}", x):
        raise argparse.ArgumentTypeError("a whole number from 1")
    return int(x)


def tell(name, text, to=None):
    """A message from the human to all agents or to one of them."""
    db = connect(run_dir(name) / "world.db")
    if not text.strip():
        sys.exit("The message is empty")
    if to is not None and to not in (here := [r[0] for r in db.execute("SELECT id FROM agents WHERE role IS NULL AND id NOT IN (SELECT agent FROM retirements)")]):
        sys.exit(f"There is no agent {to} in {name} now. There are {', '.join(map(str, here[:40])) or 'none'}")
    insert(db, "human_messages", to_agent=to, text=text)
    print(f"{'Everyone' if to is None else f'Agent {to}'} reads it at the start of the next turn")


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143)); adopt(engine.DATA)      # ended from outside, it ends what it started, as with Ctrl+C
    try:
        command()
    except KeyboardInterrupt:
        sys.exit("\nStopped. What is finished is kept; the same command goes on from there.")


def kind(file):
    """The command that runs an experiment file, by what stands in it: agents together, models on their own, or a program."""
    try:
        x = json.loads(open(file).read())
    except (OSError, ValueError):
        return "experiment"                             # which says what is wrong with the file
    return "program" if isinstance(x, dict) and "command" in x else "test" if isinstance(x, dict) and "prompts" in x else "experiment"


def missing(provider, wanted=()):
    """What keeps the models of a provider from answering here, with the way out, or None. Costs nothing: only a server of one's own is asked, for its list."""
    if provider == "mock":
        return None
    try:
        p = providers.load(provider, {"agents": []})
    except ValueError as e:
        return str(e)
    if provider != "local":
        return None if p._key.value else f"needs a key: set {p.env}"
    at = {}                                             # by server: its address, its key, the models that are wanted there
    for m in wanted or [""]:
        name, _, on = m.rpartition("@"); x, there = p.more[on] if name and on in p.more else (None, p)
        at.setdefault(there._base, (there, os.environ.get(x.get("key_env") or "") or "EMPTY" if x else os.environ.get("MODEL_EXPERIMENTS_LOCAL_KEY") or "this-computer", []))[2].append(name if x else m)
    for base, (there, key, ms) in at.items():
        try:
            have = there.listed(there._send("GET", "/models", None, 0, remote.Secret(key), 10))
        except providers.Down:
            return f"no model server answers at {base}. Start Ollama (https://ollama.com), or say where yours is: MODEL_EXPERIMENTS_LOCAL_MODEL"
        except (providers.LimitReached, AttributeError, TypeError):
            continue                                    # it answers, but has no list
        if ":11434" in base and (no := [m for m in ms if m and not {m, m + ":latest"} & have]):      # other servers take any name for the one model they have
            return f"{no[0]} is not on this computer. Get it: ollama pull {no[0]}"
    return None


def ready(who):
    """Said before the first call, or every agent would sleep through a run that then looks finished. who: (provider, model) of all that take part."""
    by = {}
    for p, m in who:
        by.setdefault(p, []).append(m)
    for p, ms in by.items():
        if why := missing(p, ms):
            sys.exit(f"{models.CATALOG[p]['label'] if p in models.CATALOG and p != 'local' else 'Your model'}: {why}\nNothing was started. Which models you can use now: {terminal.ME} models")


def checked(configs):
    """Everything that would keep these runs from working, said before the first one: settings, caps on money, keys, servers."""
    who = set()
    for c in configs:
        if c.get("agents"):                             # without any, the engine says what is needed
            c = engine.merged(c); mine = {(x["provider"], x["model"]) for x in [*c["agents"], *filter(None, [c.get("auditor")])]}; who |= mine
            providers.payable(c, {n: providers.load(n, {**c, "agents": []}) for n, _ in mine})
    ready(who)


def play_all(a):
    """python -m world experiment FILE, with agents together. The other two kinds go to stream.py."""
    from . import experiment
    with mistakes(ValueError, TypeError, AttributeError):
        spec = json.load(open(a.file))
        if a.mock and isinstance(spec, dict):
            spec = stream.made_up(addon.into(spec, os.path.dirname(a.file))); a.share = "local"
        if isinstance(spec, dict) and "agents" in spec and "arms" not in spec:
            raise ValueError(f"this file holds the settings of one run, not an experiment. Start it with: {terminal.ME} run NAME --config {a.file}")
        spec = experiment.from_file(spec, os.path.dirname(a.file)); runs = experiment.configs(spec)
    name = terminal.quoted(spec["name"]); again = f"experiment {a.file}" + " --mock" * a.mock
    if a.stop:
        return print(experiment.halted(spec))
    if a.table:
        with mistakes(ValueError):
            experiment.file_of(spec["name"], spec); return print(experiment.table(spec, a.all))      # its labels as the file has them now
    part = {**spec, "seeds": spec["seeds"][:1]} if a.try_ else spec; mine = experiment.configs(part); began = time.monotonic()
    with mistakes(ValueError, sandbox.Busy):
        experiment.changed(spec); checked(runs.values()); before = {n for n, r in experiment.rounds(part).items() if r >= spec["rounds"]}
        print(terminal.bold(spec["question"]) + f"\n{terminal.many(len(spec['arms']), 'variant')} × {terminal.many(len(part['seeds']), 'seed')} = {terminal.many(len(mine), 'run')} of {terminal.many(spec['rounds'], 'round')}, {a.at_once} at a time.", flush=True)
        most = sum(v for c in mine.values() for k, v in ((c.get("caps") or {}).get("usd") or {}).items() if k in {x["provider"] for x in c["agents"]})
        if most:
            print(f"All of them together can cost up to ${most:,.2f}, by the caps in the file.", flush=True)
        for v, says in experiment.differs(spec).items():
            print(f"  {v}: " + ("; ".join(says[:6]) + f" and {len(says) - 6} more" * (len(says) > 6) or "nothing differs"))
        to = sent(a, mine); print(flush=True)
        failed = started(part, a.at_once, to); experiment.file_of(spec["name"], spec)
        print("\n" + experiment.table(part, a.all))
    over = {n for n, r in experiment.rounds(part).items() if r >= spec["rounds"]} - before; left = len(runs) - len(mine)
    if a.try_ and over and left:
        spent = sum(cost(n) for n in over) / len(over); print(f"\n{left} runs are left: {experiment.span((time.monotonic() - began) / len(over) * left)}" + (f" and ${spent * left:,.2f}" if spent else "") + ". The same command without --try goes on from here.")
    broken(failed); first = next(iter(mine))
    terminal.after((f"read {first}", "what happened in one of the runs"), *([(f"list {name}", "the names of all runs")] if not a.mock else [(f"experiment {a.file} --try", "the real models, one seed first")]), *([(again + " --table", "this table again, without running anything")] if not a.try_ else []))


def cost(name):
    d = connect(run_dir(name) / "world.db", readonly=True)
    try:
        return d.execute("SELECT SUM(cost_usd) FROM responses").fetchone()[0] or 0
    finally:
        d.close()


class Deaf(Exception):
    """No model has ever answered in this run."""


def as_guest(name):
    """python -m world publish NAME --guest: the numbers of an experiment of any kind, and no log."""
    from . import experiment
    site, kept = os.environ.get("MODEL_EXPERIMENTS_SITE", "").rstrip("/"), engine.DATA / "guest-links.json"; links = json.loads(kept.read_text()) if kept.exists() else {}
    if not site:
        sys.exit("Say where to show it: set MODEL_EXPERIMENTS_SITE to the address of Model Experiments")
    if link := links.get(name):
        sys.exit(f"It was sent already. Your private link, to delete it or to take it into an account:\n{link}")
    folder, test = engine.DATA / "programs" / os.path.basename(name), engine.DATA / "tests" / os.path.basename(name) / "test.db"
    with mistakes(ValueError, RuntimeError, OSError):
        if (folder / "experiment.json").exists():
            spec = json.loads((folder / "experiment.json").read_text()); spec, runs = {k: v for k, v in spec.items() if k != "command"}, program.results(spec, folder)      # the command can name folders of this computer
            spec.update(arms={a: {k: v for k, v in x.items() if "/" not in str(v)} for a, x in spec["arms"].items()})
        elif test.exists():
            d = trial.connect(test, readonly=True)
            try:
                if any(m["provider"] == "mock" for m in trial.spec_of(d)["models"]):
                    raise ValueError("Its answers are made up, so there is nothing to show")
                spec, runs = trial.numbers(d)
            finally:
                d.close()
        elif plan := experiment.file_of(name):
            if experiment.made_up(plan):
                raise ValueError("Its agents are made up, so there is nothing to show")
            spec, runs = experiment.numbers(plan)
        else:
            raise ValueError(f"There is no experiment called {name}. Without an account only the numbers of an experiment can be sent, not one run with its log")
        if not runs:
            raise ValueError("No run of it is finished yet")
        def log(s, **_):
            print(s, flush=True)
            if (at := s.rpartition("\n")[2]).startswith(site + "/claim#"):
                links[name] = at; kept.write_text(json.dumps(links, indent=1)); kept.chmod(0o600)
        print(f"Sending the question, the prediction and the numbers of {terminal.many(len(runs), 'run')}. No log and no prompt is sent."); program.as_guest(site, spec, runs, log)


def parser():
    ap = terminal.Parser(prog=terminal.ME); sub = ap.add_subparsers(dest="cmd", required=True); ap.commands = sub.choices
    def add(name, help, **k):
        return sub.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".", **k)
    p = add("experiment", "run an experiment of any kind and compare its variants"); p.description += f"""
The file says which kind it is: agents together has "arms" and "base", models on
their own has "prompts", and any program has "command". docs/researchers.md shows
each. The same command goes on after a stop, and runs nothing twice.

Models on their own and programs take more options:
  {ME} test --help        --usd, --save, --end, ...
  {ME} program --help     --gpus, --slurm, ..."""
    p.add_argument("file", metavar="FILE"); p.add_argument("--try", dest="try_", action="store_true", help="a small part first, and what the rest would take"); p.add_argument("--mock", action="store_true", help="made-up agents in place of every model: free, to see that the file works")
    p.add_argument("--table", action="store_true", help="run nothing, only print what came out so far"); p.add_argument("--all", action="store_true", help="every measure in the table"); p.add_argument("--at-once", type=rounds, default=2, metavar="N", help="how many runs side by side (2)")
    p.add_argument("--stop", action="store_true", help="stop all of it, from another window: no run starts, and those under way stop between two calls"); program.choice(p)
    p = add("run", "start one run of agents from a settings file, or go on with it"); p.add_argument("name", metavar="NAME", help="letters, digits, - and _"); p.add_argument("--config", metavar="FILE", help="its settings, only the first time")
    p.add_argument("--rounds", type=rounds, metavar="N", help="play so many rounds now"); p.add_argument("--wait", action="store_true", help="when a limit is reached, wait and go on by itself"); program.choice(p)
    p = add("whatif", "take a run back to a round, change one thing, and let it go on several times with and without the change"); p.add_argument("name", metavar="NAME")
    p.add_argument("--message", metavar="TEXT", help="the change: everyone gets this message from the human, in --round"); p.add_argument("--round", type=int, metavar="N"); p.add_argument("--without-post", type=int, metavar="POST", help="the change: this post had never been there")
    p.add_argument("--rounds", type=int, default=5, metavar="N", help="how far to run on (5)"); p.add_argument("--each", type=int, default=7, metavar="N", help="how many futures on each side (7); with fewer than 7 no difference can be clear"); p.add_argument("--prediction", metavar="TEXT", help="what you expect, written down before anything runs")
    p.add_argument("--usd", type=float, default=0, metavar="DOLLARS", help="the most that all of it together may cost, for models that cost money"); p.add_argument("--at-once", type=rounds, default=2, metavar="N", help="how many runs side by side (2)"); program.choice(p)
    p = add("list", "what is on this computer: experiments and runs"); p.add_argument("name", nargs="?", metavar="EXPERIMENT", help="the runs of this one")
    p = add("read", "what happened in a run, or what an experiment found"); p.add_argument("name", metavar="NAME"); p.add_argument("--round", type=rounds, metavar="N", help="everything that was done in this round"); p.add_argument("--agent", metavar="AGENT", help="only this one, by number or name")
    p.add_argument("--prompt", action="store_true", help="what the agent was told, word for word, with --round and --agent"); p.add_argument("--all", action="store_true", help="all rounds, or every measure of an experiment")
    p = add("export", "write the whole log of a run into files, one JSON line for each row"); p.add_argument("name", metavar="NAME"); p.add_argument("--inspect", action="store_true", help="as one .eval file, for Inspect and Inspect Scout")
    p = add("say", "write to the agents of a run"); p.add_argument("name", metavar="NAME"); p.add_argument("text", metavar="TEXT"); p.add_argument("--to", type=int, metavar="AGENT", help="only to the agent with this number")
    for c, h in (("stop", "stop a run before its next model call"), ("resume", "allow a stopped run to go on. Then start it with run")):
        add(c, h).add_argument("name", metavar="NAME")
    p = add("models", "the models you can use now, and what they cost"); p.add_argument("word", nargs="?", metavar="WORD", help="only those with this in their name"); p.add_argument("--all", action="store_true", help="older ones too")
    add("settings", "what an experiment with agents can change").add_argument("word", nargs="?", metavar="WORD", help="one setting, or a word from its description; “measures” lists what is counted")
    if INSTALLED:
        add("examples", "put the examples, the documents and AGENTS.md into a folder").add_argument("folder", nargs="?", default=".", metavar="FOLDER", help="this one, unless you say")
    box = add("build-sandbox", "build the sealed box that agents' programs run in. It needs Docker")
    box.add_argument("--browser", action="store_true", help="also the one in which agents open and play the pages they make, about 1.4 GB"); box.add_argument("--lean", action="store_true", help="also the one that checks proofs, about 3.5 GB")
    box.add_argument("--computer", action="store_true", help="also the computer that agents of a run can have for themselves, with compilers, Blender and ffmpeg, several GB")
    p = add("servers", "your own model servers, such as vLLM: a model on one is called MODEL@NAME"); p.add_argument("do", choices=("add", "remove", "list"), nargs="?", default="list"); p.add_argument("name", nargs="?", metavar="NAME"); p.add_argument("url", nargs="?", metavar="ADDRESS")
    p.add_argument("--key-env", metavar="VARIABLE", help="the environment variable that holds its key"); p.add_argument("--settings", metavar="JSON", help="sent with every call to it, unless a run says otherwise")
    stream.options(add("share", stream.ABOUT)); connect_.options(add("connect", connect_.ABOUT))
    p = add("publish", "show a run at Model Experiments after its end, to everyone unless you chose private"); p.add_argument("name", metavar="NAME"); p.add_argument("--title"); program.choice(p, ("public", "private")).add_argument("--guest", dest="share", action="store_const", const="guest", help=program.GUEST)
    from . import bring
    bring.options(add("bring", "runs that Trackio, Weights & Biases, MLflow or a file kept, as one experiment"))
    hub.options(add("hub", "what Model Experiments can do, from here: ask a question, propose an experiment, add a finding, search, read"))
    p = add("test", "an experiment with models on their own: the same prompts many times, and what comes out is counted. `experiment FILE` does the same"); p.add_argument("file", metavar="FILE"); p.add_argument("--at-once", type=rounds, default=2, metavar="N", help="how many calls side by side (2)")
    p.add_argument("--try", dest="try_", nargs="?", type=rounds, const=3, metavar="N", help="first only N answers for each prompt and model (3), with a few to read and what the rest would take"); p.add_argument("--mock", action="store_true", help="made-up answers in place of every model: free, to see that the file works")
    p.add_argument("--table", action="store_true", help="run nothing, only print what came out so far"); p.add_argument("--save", metavar="FILE", help="every answer as a table, .csv or .jsonl")
    p.add_argument("--usd", type=float, default=trial.USD, metavar="DOLLARS", help=f"pause before it has cost more than this, all its calls together ({trial.USD} unless you say)"); p.add_argument("--end", metavar="REASON", help="end the experiment early, for good, also while it runs: only complete rounds count, and its page gives your reason")
    p.add_argument("--reviewed", action="store_true", help="you have looked through what OpenAI's models wrote"); program.choice(p)
    program.options(add("program", "an experiment with any program of yours: once for each variant and seed, and the numbers it prints are compared. `experiment FILE` does the same"))
    return ap


def asked(argv):
    """What somebody typed, or None for the overview."""
    ap = parser()
    if not argv or argv[0] in ("-h", "--help", "help") and len(argv) == 1:
        return None
    if argv[0] == "help":
        argv = [argv[1], "--help"]
    if not argv[0].startswith("-") and argv[0] not in ap.commands:
        terminal.no_such(argv[0], list(ap.commands))
    if argv[0] == "experiment":                         # one word for all three kinds
        argv[0] = next((k for x in argv[1:] if not x.startswith("-") and (k := kind(x)) != "experiment"), "experiment")
    a, more = ap.parse_known_args(argv)
    if more:
        ap.commands[a.cmd].unknown(more)
    return a


def command():
    if not (a := asked(sys.argv[1:])):
        return print(terminal.overview())
    if a.cmd == "build-sandbox":
        with mistakes():
            print(sandbox.build())
            if a.lean:
                from . import lean
                print(lean.build())
            if a.browser:
                from . import pages
                print(pages.build())
            if a.computer:
                from . import computer
                print(computer.build())
        return
    if a.cmd == "examples":
        with mistakes():
            return terminal.unpack(a.folder)
    if a.cmd == "share":
        return stream.share(a.to)
    if a.cmd == "connect":
        return connect_.main(a)
    if a.cmd == "hub":
        return hub.main(a, stream.settings().get("key"))
    if a.cmd == "servers":
        return my_servers(a)
    if a.cmd == "models":
        return terminal.known(a.word, a.all, missing)
    if a.cmd == "settings":
        return terminal.settings(a.word)
    if a.cmd == "list":
        return terminal.listed(a.name)
    if a.cmd == "read":
        return terminal.read(a)
    if a.cmd == "test":
        with mistakes():
            if not (a.mock or a.table or a.end):
                x = json.load(open(a.file)); ready({(m["provider"], m["model"]) for m in [*(x.get("models") or []), (x.get("judge") or {}).get("model")] if trial.callable_(m)})
            stream.try_out(a)
        return a.table or terminal.after((f"experiment {a.file}" + " --mock" * a.mock + " --save answers.csv", "every answer in a table") if not a.try_ else (f"experiment {a.file}" + " --mock" * a.mock, "all of it"), *([(f"experiment {a.file} --try", "the real models, a small part first")] if a.mock else []))
    if a.cmd == "bring":
        from . import bring
        return bring.main(a, stream.SITE, stream.settings().get("key"))
    if a.cmd == "program":
        with mistakes():
            return stream.program_too(a)
    if a.cmd == "experiment":
        return play_all(a)
    with mistakes(ValueError):
        d = run_dir(a.name)
    if a.cmd == "run":
        with mistakes(ValueError):
            cfg = addon.into(json.load(open(a.config)), os.path.dirname(a.config)) if a.config else None
            if kind(a.config or "") != "experiment" or isinstance(cfg, dict) and "arms" in cfg:
                raise ValueError(f"this file is an experiment, not the settings of one run. Start it with: {terminal.ME} experiment {a.config}")
            had = (d / "config.json").exists()
            if isinstance(cfg, dict) and not had:
                checked([cfg])
            world = open_world(a.name, cfg)
        if a.rounds is None and wealth.finished(world.db, world.cfg["max_rounds"] or 10 ** 9):
            print(f"Finished round {wealth.last_round(world.db)} already, its last"); return terminal.after((f"read {a.name}", "what happened"), (f"run {a.name} --rounds 5", "play 5 rounds more"))
        if had:
            ready({(x["provider"], x["model"]) for x in world.cfg["agents"]})
        asks = "SELECT COUNT(*), COALESCE(SUM(status='ok'), 0), MAX(CASE WHEN status<>'ok' THEN error END) FROM responses"
        def heard():                                    # a run in which nothing answers would pass with all agents asleep, and look finished
            n, ok, why = world.db.execute(asks).fetchone()
            if n and not ok:
                raise Deaf(why)
        def log(n):
            heard(); print(f"{time.strftime('%H:%M:%S')} round {n}", flush=True)
        live, over = None, False
        if (to := stream.wanted(a)) != "local":
            why = stream.why_not(a.name)
            if why:
                print(f"Not sent: {why}")
            else:
                live = stream.Stream(a.name, access=to).start()
        try:
            while True:
                try:
                    r = world.run(a.rounds, log=log); heard()
                    break
                except (providers.LimitReached, sandbox.SandboxUnavailable) as e:
                    if not a.wait or isinstance(e, providers.Spent):
                        raise
                    print(f"{time.strftime('%H:%M:%S')} waiting: {e}", flush=True)
                    for _ in range(120):
                        if world.stop_file.exists(): break
                        time.sleep(1)
            over = wealth.finished(world.db, world.cfg["max_rounds"] or 10 ** 9)
            print(f"Finished round {r}")
            spent, lost = cost(a.name), world.db.execute("SELECT COUNT(*) FROM done WHERE outcome='asleep'").fetchone()[0]
            if spent or lost:
                print(", ".join([*([f"${spent:,.2f} spent"] if spent else []), *([f"{terminal.many(lost, 'turn')} without an answer from the model"] if lost else [])]))
            if "experiment" not in world.cfg:
                terminal.after((f"read {a.name}", "what the agents said and did"), (f'whatif {a.name} --round 2 --message "TEXT"', "go back and change one thing"))
        except Deaf as e:
            sys.exit(f"Stopped: no model has answered yet. The last error: {e}. Correct that, and take a new name for the run, because its first round is lost")
        except Stopped as e:
            sys.exit(f"Stopped: {e}. Go on with: {ME} resume {a.name}")
        except providers.Spent as e:
            sys.exit(f"Stopped: {e}. The cap belongs to the settings of the run and stays as it is. A new run can have a higher one.")
        except providers.LimitReached as e:
            sys.exit(f"Paused: {e}. Run the same command later to go on.")
        except sandbox.SandboxUnavailable as e:
            sys.exit(f"Paused: agents' programs run only in the sandbox, and it is not there. Is Docker installed and running? {e}")
        finally:
            if live:
                live.stop(over)
        return
    if a.cmd == "publish" and a.share == "guest":
        return as_guest(a.name)
    if not (d / "world.db").exists():
        elsewhere = next((f for f in (engine.DATA / "tests" / a.name / "test.db", engine.DATA / "programs" / a.name) if f.exists()), None)
        sys.exit(f"{a.name} is an experiment without agents, and “{a.cmd}” is for one run of agents. " + ("All its answers and calls, as SQLite: " if elsewhere.is_file() else "What each run printed: ") + str(elsewhere) if elsewhere else f"There is no run named {a.name}. See all: {terminal.ME} list")
    if a.cmd == "whatif":
        if a.message is None and a.without_post is None:
            sys.exit(f'Say what to change: --message "TEXT" --round 3, or --without-post POST\nExample: {terminal.ME} {terminal.EXAMPLES["whatif"][0]}')
        return what_if(a)
    if a.cmd == "stop":
        (d / "stop").write_text("stopped by hand"); print(f"{a.name} stops after the calls that are on their way. Go on with: {ME} resume {a.name}, and then run")
    elif a.cmd == "resume":
        (d / "stop").unlink(missing_ok=True); print(f"{a.name} may go on. Start it with: {ME} run {a.name}")
    elif a.cmd == "say":
        tell(a.name, a.text, a.to)
    elif a.cmd == "export" and a.inspect:
        from . import scout
        n = scout.write(connect(d / "world.db", readonly=True), a.name, d / f"{a.name}.eval"); print(f"{n} turns in {d / (a.name + '.eval')}")
    elif a.cmd == "export":
        export(connect(d / "world.db", readonly=True), d / "export"); n = len(list((d / "export").glob("*"))); print(f"{n} files in {d / 'export'}")
    elif a.cmd == "publish":
        why, reviewed = stream.why_not(a.name), False
        if why and "OpenAI" in why:
            print("OpenAI's rules ask you to look through what its models wrote before you publish it.\nThe whole log as text: " + f"{ME} export {a.name}")
            reviewed = input("I have looked through it. Type yes: ").strip().lower() == "yes"
            why = None if reviewed else "nothing was sent"
        elif why and "Claude plan" in why and why != stream.NO_EMAIL:      # its prompts named the owner, and every row is cleaned of that before it leaves
            print("Your email address, name, folders and keys are taken out of everything that is sent."); why = None
        if why:
            sys.exit(why[0].upper() + why[1:])
        s = stream.Stream(a.name, access=stream.shown(a), title=a.title, reviewed=reviewed)
        n = s.send(over=True); print(f"{n} rows sent. To see at {s.link}{s.until}")


if __name__ == "__main__":
    main()
