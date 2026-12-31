"""model-experiments <command>: agent runs on your own computer. This is the whole command line of the open engine."""
import argparse, contextlib, hashlib, importlib.util, json, os, pathlib, re, shlex, shutil, signal, sqlite3, sys, time, urllib.parse

from . import INSTALLED, ME, VERSION, engine, experiment, hub, models, program, providers, remote, sandbox, settings, shape, stream, terminal, trial, wealth
from .db import connect, export
from . import connect as connect_
from .engine import Stopped, open_run, run_dir


class Local(remote.ChatAPI):
    """Open models behind any program with the usual chat address, such as Ollama, LM Studio, vLLM, SGLang or llama.cpp, on this computer or another.
    MODEL_EXPERIMENTS_LOCAL_MODEL is its address, and MODEL_EXPERIMENTS_LOCAL_KEY its key if it wants one. There can be any number of servers more, each with a name
    (model-experiments servers add NAME ADDRESS): "llama-3.3-70b@big" is the model llama-3.3-70b on the server big."""
    id, label, real_money, shortest = "local", "This computer", False, 1
    ASK = {"temperature", "top_p", "top_k", "min_p", "seed", "stop", "presence_penalty", "frequency_penalty", "repetition_penalty", "logit_bias"}      # sent on as they are
    takes = ASK | {"effort", "max_tokens", "extra"}
    OURS = {"model", "messages", "stream", "n", "tools", "functions", "max_tokens"}

    def __init__(self, cfg):
        self._base, self.full = os.environ.get("MODEL_EXPERIMENTS_LOCAL_MODEL", "http://127.0.0.1:11434/v1").rstrip("/"), set(); self.its = set()
        self._http = remote.httpx2.Client(trust_env=False, timeout=remote.httpx2.Timeout(1800, connect=10), limits=remote.httpx2.Limits(max_connections=None))
        self.more = {k: (v, Local.at(self, v)) for k, v in servers().items()}

    def at(self, x):
        o = object.__new__(Local); o.__dict__.update(self.__dict__, _base=x["url"].rstrip("/"), full=set(), more={}); return o

    def complete(self, model, settings, system, prompt, meta=None):
        name, _, on = model.rpartition("@")
        if name and on in self.more:
            x, there = self.more[on]; return there.ask(name, {**x.get("settings", {}), **settings}, system, prompt, os.environ.get(x.get("key_env") or "") or "EMPTY", on)
        if why := self.astray(model):
            raise remote.fail(providers.LimitReached, why)
        return self.ask(model, settings, system, prompt, os.environ.get("MODEL_EXPERIMENTS_LOCAL_KEY") or "this-computer", None)

    def astray(self, model):
        """What to say when a model names a server that is not known here, or None. Otherwise the usual server would answer in its place, with whatever model it has. A model may have an @ of its own: then that server lists it."""
        name, _, on = model.rpartition("@")
        if not name or on in self.more or model in self.its:
            return None
        try:
            have = self.listed(self._send("GET", "/models", None, 0, remote.Secret(os.environ.get("MODEL_EXPERIMENTS_LOCAL_KEY") or "this-computer"), 10))
        except (providers.LimitReached, AttributeError, TypeError):
            have = None                                 # it answers, but has no list, so nobody can tell
        if have and not {remote.plain(model), model + ":latest"} & have:
            return f"there is no server {on} on this computer. Add it: {terminal.ME} servers add {on} ADDRESS"
        self.its.add(model)

    def ask(self, model, settings, system, prompt, key, on):
        body = {"model": model, **{k: v for k, v in settings.items() if k in self.ASK}, **({"reasoning_effort": settings["effort"]} if settings.get("effort") else {}), **{k: v for k, v in (settings.get("extra") or {}).items() if k not in self.OURS},
                "messages": [*([{"role": "system", "content": system}] if system else []), *({"role": b["role"], "content": b["content"]} for b in settings.get("before") or ()), {"role": "user", "content": prompt}]}
        most = min(settings.get("max_tokens", remote.MAX_TOKENS), remote.MOST_TOKENS)
        for again in (False, True):
            try:                                        # a small model has no room for a long answer: then the server says how much is left
                r = self._send("POST", self.path, body if model in self.full else {**body, "max_tokens": most}, 0, remote.Secret(key), max(1800, most / 25)); break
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
            sys.exit(f"Give it a short name and its address, such as: {ME} servers add big http://10.0.0.4:8000/v1")
        try:
            more = json.loads(a.settings) if a.settings else {}
        except ValueError:
            more = None
        if not isinstance(more, dict):
            sys.exit('--settings is a JSON object, such as {"temperature": 0, "extra": {"chat_template_kwargs": {"enable_thinking": false}}}')
        if odd := sorted(set(more) - Local.takes):
            sys.exit(f"--settings takes {', '.join(sorted(Local.takes))}, and not {odd[0]}. Put anything else your server understands in extra: " + json.dumps({"extra": {odd[0]: more[odd[0]]}}))
        have = servers({**have, a.name: {"url": a.url, **({"key_env": a.key_env} if a.key_env else {}), **({"settings": more} if more else {})}})
    elif a.do == "remove":
        if a.name not in have:
            sys.exit(f"There is no server named {a.name}. See all: {ME} servers")
        have = servers({k: v for k, v in have.items() if k != a.name})
    for k, v in have.items():                           # which models are there, asked for free
        try:
            o = Local({}).more[k][1]; ms = sorted(o.listed(o._send("GET", "/models", None, 0, remote.Secret(os.environ.get(v.get("key_env") or "") or "EMPTY")))); said = ", ".join(f"{m}@{k}" for m in ms[:8]) + (f" and {len(ms) - 8} more" if len(ms) > 8 else "")
        except (providers.Down, providers.LimitReached) as e:
            said = f"doesn't answer now ({e})"
        print(f"{k}  {v['url']}  {said}")
    if not have:
        print(f"No servers yet. Add one: {ME} servers add NAME http://ADDRESS:8000/v1")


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


EACH = program.enough(dict(arms={"as it was": {"branch": 1}, "changed": {}}), program.LOOKED)      # runs on each side


def what_if(a):
    """Both sides share one past, word for word, and are then compared like the arms of an experiment. Run it again to go on or to see the table."""
    from . import whatif
    whatif.CAN.update(models.CATALOG, ("local",))
    change = {"post": a.without_post} if a.without_post is not None else {"message": a.message, "round": a.round}; own = [a.measure, a.title] if a.measure or a.title else []
    try:
        good = program.enough(dict(arms={"as it was": {"branch": 1}, "changed": {}}, main=a.measure), program.LOOKED)
        a.each = good if a.each is None else a.each
        file = engine.DATA / "experiments" / f"whatif-{hashlib.sha256(json.dumps([a.name, change, a.rounds, a.each, *own]).encode()).hexdigest()[:10]}.json"
        if a.measure and a.measure not in (all_ := experiment.all_known({"base": json.loads((run_dir(a.name) / "config.json").read_text())})):
            raise ValueError(f"there is no measure “{a.measure}”{shape.meant(a.measure, all_) or "."} All of them: {ME} help measures")
        if a.title and not file.exists() and terminal.find(a.title):
            raise ValueError(f"“{a.title}” already exists here. Choose another name")
        if not 1 <= a.each <= 50:
            raise ValueError("--each takes 1 to 50 runs on each side")
        plan = whatif.look(a.name, change, a.rounds)
    except ValueError as e:
        sys.exit(shape.sentence(str(e)))
    if file.exists():
        spec = json.loads(file.read_text())
    else:
        paid = sorted({x["provider"] for x in plan["agents"]} - {"mock", "local", whatif.PLAN}); caps = dict(plan["old"]["caps"]["usd"])
        if paid:
            db = connect(run_dir(a.name) / "run.db", readonly=True)
            spent = dict(db.execute("SELECT c.provider, SUM(r.cost_usd) FROM responses r JOIN calls c ON c.id=r.call JOIN turns t ON t.id=r.turn WHERE t.round<? GROUP BY 1", (plan["round"],)).fetchall()); db.close()
            guess = 2 * a.each * whatif.price(plan, [(x["provider"], x["model"]) for x in plan["agents"]])
            if a.usd < guess:
                sys.exit(f"This should cost about ${guess:.2f}. Allow it with --usd, or nothing starts")
            caps.update({p: (spent.get(p) or 0) + a.usd / (2 * a.each) / len(paid) for p in paid})      # the shared past counts as spent in every branch
        same, other = (whatif.config(a.name, plan, change, x) for x in (False, True))
        base = {k: v for k, v in same.items() if k not in ("seed", "branch", "max_rounds", "voice")}; base["caps"] = {**base["caps"], "usd": caps}
        arms = {side: {"branch": c["branch"], **({"voice": c["voice"]} if c.get("voice") else {})} for side, c in zip(whatif.SIDES, (same, other))}
        spec = dict(name=a.title or file.stem, **({"main": a.measure, "planned": a.each} if a.measure else {}), question=f"What if {plan['says']}?", prediction=a.prediction or shape.NOTHING, rounds=plan["last"], run=same["seed"], seeds=list(range(1, a.each + 1)), base=base, arms=arms)
        runs = experiment.configs(spec); who = {x["id"]: x["provider"] for x in plan["agents"]}
        try:
            for n, c in runs.items():
                engine.Run(n, c).db.close()
            whatif.split(a.name, plan, change, list(runs), lambda x: (who[x["id"]], None, None))
        except BaseException:                           # nothing has run: take back what is half made
            for n in runs:
                shutil.rmtree(run_dir(n), ignore_errors=True)
            raise
        file.parent.mkdir(parents=True, exist_ok=True); file.write_text(json.dumps(spec, indent=2))
    print(f"{spec['question']}\n{2 * a.each} runs go on from the start of round {plan['round']} to the end of round {plan['last']}, about {2 * a.each * plan['calls']} model calls in all."
          + (f"\n{plan['met']} of {len(plan['agents'])} agents had already seen the post in its original round, so they remember it on both sides." if plan["met"] else ""), flush=True)
    if program.hopeless(spec, experiment.LOOKED, "posts per turn"):
        print(f"Careful: with {terminal.many(a.each, 'run')} on each side nothing can come out clear. --each {good} is enough.")
    if not spec.get("main"):
        print('No deciding measure is named. To name one, add for example --measure "posts per turn".')
    to = sent(a, experiment.configs(spec)); print(flush=True); failed = experiment.start(spec, a.at_once, to); print("\n" + terminal.folded(experiment.table(spec))); broken(failed)
    terminal.after((f"show {spec['name']} --all", "every measure"), (f"show {spec['name']}/{whatif.SIDES[1]}/1", "what happened in one of the runs"))


def broken(failed):
    if failed:
        print(f"\n{terminal.many(len(failed), 'run')} didn't get to the end. The first said: {next(iter(failed.values()))}\nThe same command continues where they stopped."); sys.exit(1)


SITE_HERE = importlib.util.find_spec(__package__ + ".site.app") is not None      # the site's own computer reads the runs of agents out of their folders


def where(a):
    return a.share or "local" if SITE_HERE else stream.wanted(a)


def sent(a, runs):
    """Where the runs of one experiment go, said once before they start, as words for the command of each."""
    to = where(a)
    if to == "local":
        if not SITE_HERE or a.share:
            print("These runs stay on this computer.", flush=True)
        return ["--local"]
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
        sys.exit(f"The file isn't valid JSON: {e.msg} in line {e.lineno}, column {e.colno}")
    except more as e:
        sys.exit(shape.sentence(str(e)))
    except sandbox.SandboxUnavailable as e:
        sys.exit(f"Agents' programs only run in the sandbox, and it isn't there. Is Docker installed and running? Agents that don't write programs don't need it: --set code=false. {e}")


def whole(x):
    if not re.fullmatch(r"[1-9]\d{0,8}", x):
        raise argparse.ArgumentTypeError("a whole number from 1")
    return int(x)


def dollars(x):
    if not re.fullmatch(r"\d+(\.\d+)?", x):
        raise argparse.ArgumentTypeError("dollars, such as 5 or 0.50")
    return float(x)


def tell(name, text, to=None):
    """A message from the human to all agents or to one of them."""
    cfg = json.loads((run_dir(name) / "config.json").read_text()); who = "Everyone" if to is None else f"Agent {to}"
    try:
        engine.tell(name, text, to)
    except ValueError as e:
        sys.exit(f"{str(e)[:1].upper()}{str(e)[1:]}" + (f". To see what a message does, send it in a copy: {ME} change {terminal.called(name, cfg)} --round 2 --message {terminal.quoted(text)}" if "experiment" in cfg and text.strip() else ""))
    print(f"{who} reads it when the run continues. The run is finished, so play more: {ME} run {name} --rounds 5" if terminal.state(name, cfg)[0] else f"{who} reads it at the start of the next turn")


def main():
    program.fold = terminal.folded
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))      # ended from outside, it ends what it started, as with Ctrl+C
    try:
        command()
    except KeyboardInterrupt:
        sys.exit("\nStopped. What's finished is kept, and the same command continues from there.")
    except EOFError:                                    # a script, or Ctrl+D where a person was asked
        sys.exit("\nNo one answered, so nothing more was done. If no one is at the keyboard, set it in the command or in the environment: --yes, --public, --private or --local, MODEL_EXPERIMENTS_KEY, MODEL_EXPERIMENTS_CODE")
    except BrokenPipeError:                             # whoever read it, such as head, has enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno()); sys.exit(1)


def missing(provider, wanted=()):
    """What keeps the models of a provider from answering here, with the way out, or None. Costs nothing: only a server of one's own is asked, for its list."""
    if provider == "mock":
        return None
    try:
        p = providers.load(provider, {"agents": []})
    except ValueError as e:
        return str(e)
    if provider == "claude-plan":                       # only in the owner's own copy, and it has no key
        return None
    if provider != "local":
        return None if p._key.value else f"needs a key: set {p.env}"
    for m in wanted or ():
        with contextlib.suppress(providers.Down):       # said below
            if why := p.astray(m):
                return why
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
            return f"{no[0]} isn't on this computer. Get it: ollama pull {no[0]}"
    return None


def ready(who):
    """Said before the first call, or every agent would sleep through a run that then looks finished. who: (provider, model) of all that take part."""
    by = {}
    for p, m in who:
        by.setdefault(p, []).append(m)
    for p, ms in by.items():
        if why := missing(p, ms):
            sys.exit(f"{models.CATALOG[p]['label'] if p in models.CATALOG and p != 'local' else ', '.join(sorted({*ms}))}: {why}. Nothing was started. Which models you can use now: {terminal.ME} help models")


def checked(configs):
    """Everything that would keep these runs from working, said before the first one: settings, caps on money, keys, servers."""
    who = set()
    for c in configs:
        if c.get("agents"):                             # without any, the engine says what is needed
            c = engine.merged(c); mine = {(x["provider"], x["model"]) for x in [*c["agents"], *filter(None, [c.get("auditor")])]}; who |= mine
            providers.payable(c, {n: providers.load(n, {**c, "agents": []}) for n, _ in mine})
    ready(who)


BIG = 100_000                                            # model calls that nobody starts by a slip of the finger


def sure(calls, a, begun=False):
    """A question before something very large, such as a million agents by a zero too many."""
    if calls <= BIG or begun or a.yes or os.environ.get(experiment.PART):
        return
    if not sys.stdin.isatty():
        sys.exit(f"Nothing was started: that is at least {calls:,} calls. If you mean it, add --yes")
    if input(f"That is at least {calls:,} calls. Type yes to start: ").strip().lower() != "yes":
        sys.exit("Nothing was started")


def size(what, spec, n=1):
    """(how large it is, in one line, how many calls that is at least). n: runs of agents."""
    say = terminal.many
    if what == "models":
        calls = trial.rounds(spec) * sum(1 + len(p.get("then") or ()) for p in spec["prompts"]) * len(spec["models"]); real = [m for m in trial.asked(spec) if m["provider"] not in ("mock", "local")]
        return f"{say(len(spec['prompts']), 'prompt')} × {say(len(spec['models']), 'model')} × {trial.rounds(spec):,} = {say(calls, 'call')}" + (" and as many of the judge" if trial.judge_of(spec) else "") + ("" if real else ", free"), calls
    cs = [spec] if what == "run" else list(experiment.configs(spec).values()); crews = [sum(a.get("count", 1) for a in c.get("agents") or ()) for c in cs]; rounds = cs[0].get("max_rounds")
    calls = round(sum(crews) / len(cs) * n * (rounds or 1)); who = {a["provider"] for c in cs for a in c.get("agents") or ()}
    most = sum(v for c in cs for k, v in ((c.get("caps") or {}).get("usd") or {}).items() if k in who) * n / len(cs)
    made = " made-up" if who == {"mock"} else ""
    return (f"{say(n, 'run')} of {say(len(spec['arms']), 'variant')}, " if what == "agents" else "") + f"{min(crews):,}{f' to {max(crews):,}' if max(crews) > min(crews) else ''}{made} agent{'s' * (max(crews) != 1)}, " + (say(rounds, "round") if rounds else "no last round") + f", at least {say(calls, 'call')}, " + (f"up to ${most:,.2f} by the caps" if most else "free" if who <= {"mock", "local"} else "on your plan" if who <= {"mock", "local", "claude-plan"} else "for money, with no limit named yet"), calls


def capped(spec, usd):
    """--usd for runs of agents: the most that all of them may cost, shared out as a cap for each run and company. Caps in the file stay as they are, and must fit."""
    cs = experiment.configs(spec).values(); paid = [{x["provider"] for x in [*c["agents"], *filter(None, [c.get("auditor")])]} - {"mock", "local", "claude-plan"} for c in cs]; need = sum(map(len, paid))
    if not need:
        return spec
    have = [((c.get("caps") or {}).get("usd") or {}) for c in cs]; most = sum(h.get(p, 0) for h, ps in zip(have, paid) for p in ps)
    if all(p in h for h, ps in zip(have, paid) for p in ps):
        if usd is not None and most > usd + 1e-9:
            raise ValueError(f"the caps in the file add up to ${most:,.2f}, more than --usd {usd:g}. Lower them, or leave them out and --usd is shared out among the runs")
        return spec
    had = experiment.file_of(spec["name"]); old = ((had or {}).get("base", {}).get("caps") or {}).get("usd")
    if usd is None and not old:
        raise ValueError("models that cost money need a limit. Say how much all runs together may cost at most, such as --usd 5")
    caps = spec["base"].get("caps") or {}; new = old or {p: usd / need for p in sorted(set().union(*paid))}      # what began keeps its caps
    return {**spec, "base": {**spec["base"], "caps": {**caps, "usd": {**new, **(caps.get("usd") or {})}}}}


def shipped(name):
    """The file that somebody means: as it stands, or one of the examples that come along."""
    if os.path.isfile(name):
        return name
    part, _, rest = name.partition("/")
    if part == "examples" and rest:
        return next((str(f) for f in (sandbox.ROOT / "examples" / rest, sandbox.ROOT / "deploy/open/examples" / rest) if f.is_file()), None)


def play(a):
    """run FILE or NAME: every kind of experiment, one run of agents, or on with what is here."""
    again = " ".join([f"run {terminal.quoted(a.name)}", *(f"{k} {shlex.quote(str(v))}" for k, vs in (("--name", [a.title]), ("--set", a.set or []), ("--rounds", [a.rounds]), ("--runs", [a.runs]), ("--usd", [a.usd])) for v in vs if v is not None)]); told = again + " --mock" * bool(a.mock)
    if a.save:
        with mistakes(ValueError):
            writable(a.save, (".csv", ".jsonl"))        # before anything is paid for
    with mistakes(ValueError, TypeError, AttributeError):
        file = a.config or shipped(a.name)
        if not file and (a.name.endswith(".json") or "/" in a.name and os.path.isdir(os.path.dirname(a.name))):
            open(a.name).close()                        # says why not
        if file:
            folder, stem = os.path.dirname(file) or ".", os.path.splitext(os.path.basename(file))[0]
            raw = shape.load(file); raw = shape.put(raw, a.set or (), None if a.config else a.rounds, a.runs, a.title) if isinstance(raw, dict) else raw; what, x = shape.read(raw, folder, stem)
            if what == "agents":
                x = experiment.from_file(raw, folder, stem)
            if a.config and what != "run":
                raise ValueError(f"this file is an experiment, not the settings of one run. Start it with: {ME} run {a.config}")
            if a.mock:
                if what == "program":
                    raise ValueError("a program calls no model here, so there is nothing to make up. Try a part of it first: --try")
                x = stream.made_up(x)
        else:
            t = terminal.found(a.name, verb="run") if terminal.find(a.name) else None
            if not t:
                near = shape.close(a.name, [y.says for y in sum(terminal.things(), [])]); raise ValueError(f"there's no file or anything else here named {a.name}" + (f". Did you mean {near[0]}?" if near else "") + f"\nTo start something new, name its file: {ME} run examples/first.json. What a file looks like: {ME} help file")
            what, x, folder = t.kind, t.spec, None
            if a.set or a.mock or a.title or a.runs and what not in ("agents", "program") or a.rounds and what != "run":
                raise ValueError(f"“{t.says}” has already started, so its settings can't change. Change its file and start that under a new name: {ME} run FILE --name {terminal.slug(t.says)}-2")
            if what == "models":
                x = {k: v for k, v in terminal.spec_of(t).items() if k not in ("seed", "ended")}
            elif what == "program":
                if not (at := t.at / "from.json").exists():
                    raise ValueError(f"the location of its program wasn't saved when it started. Start it with its file: {ME} run FILE")
                folder = json.loads(at.read_text())["folder"]
            elif not x:
                raise ValueError(f"the file of {t.says} isn't saved here. Start it with its file: {ME} run FILE")
            if a.runs:
                if a.runs < len(x["seeds"]):
                    raise ValueError(f"it already has {len(x['seeds'])} runs of each variant")
                x = {**x, "seeds": [*x["seeds"], *(i for i in range(1, a.runs + len(x["seeds"]) + 1) if i not in x["seeds"])][:a.runs]}
    for k, only in dict(end="models", reviewed="models", gpus="program", slurm="program", job="program", publish="program", only_arm="program", only_seed="program", usd="models agents run").items():
        if getattr(a, k) not in (None, False) and what not in only.split():
            sys.exit(f"--{k.replace('_', '-').replace('only-arm', 'only-variant')} is only for " + ("a program" if only == "program" else "models on their own" if only == "models" else "what calls a model") + f". This is {dict(run='one run of agents', agents='an experiment with agents', models='one with models on their own', program='one with a program')[what]}")
    if what == "run":
        if a.try_ is not None or a.table or a.stop:
            sys.exit(f"--{'try' if a.try_ is not None else 'table' if a.table else 'stop'} is for an experiment, and this is one run. " + (f"Play some rounds of it: {ME} {told} --rounds 1" if a.try_ is not None else f"{ME} {'show' if a.table else 'stop'} {a.name}"))
        name = a.name if a.config else t.name if not file else a.title or (str(raw.get("name")) if raw.get("name") else program.named(stem, 40)) + "-mock" * bool(a.mock)
        return one_run(a, name, x if file else None, fresh=bool(file) and not a.config)
    if what == "agents":
        return play_all(a, x, told)
    if what == "models":
        with mistakes():
            if not (a.table or a.end or a.stop):
                with mistakes(ValueError):
                    spec = trial.check(trial.as_begun({**{k: v for k, v in x.items() if k not in ("idea", "access", "held")}, **({"items": trial.from_file(x["items"], folder)} if isinstance(x.get("items"), dict) else {})}, engine.DATA / "tests"), home=True)
                says, calls = size(what, spec); real = any(m["provider"] not in ("mock", "local") for m in trial.asked(spec)); ready({(m["provider"], m["model"]) for m in trial.asked(spec)}); print(terminal.bold(spec["question"]) + f"\n{says}" + (f", up to ${a.usd or trial.USD:g}" if real else ""), flush=True)
                warned(trial.hopeless(spec), spec); sure(calls, a, a.try_ is not None or not file)
            a.at_once = a.at_once or settings.START["at_once"]; a.usd = trial.USD if a.usd is None else a.usd; a.try_ = a.try_ or 3 if a.try_ is not None else None; name = stream.try_out(a, x, folder)
        return None if a.table or a.stop else terminal.after((f"save {name} answers.csv", "every answer in a table") if a.try_ is None else (told, "all of it"), *([(f"{again} --try", "the real models, a small part first")] if a.mock else []))
    with mistakes():
        a.try_ = a.try_ is not None
        if not (a.table or a.stop or a.slurm is not None or a.job is not None or a.publish):
            with mistakes(ValueError):
                spec = program.check(program.as_begun({k: v for k, v in x.items() if k not in ("idea", "access")}, engine.DATA / "programs"))
            print(terminal.bold(spec["question"]) + f"\n{terminal.many(len(program.order(spec)), 'run')} of {terminal.many(len(spec['arms']), 'variant')}, on this computer" + (f", up to {spec['minutes']:g} minutes each" if spec.get("minutes") else ""), flush=True); warned(program.hopeless(spec, 5), spec)
        stream.program_too(a, x, folder)
        if not (a.table or a.stop or a.slurm is not None or a.job is not None or a.publish):
            terminal.after((told, "all of it") if a.try_ else (f"save {spec.get('name') or program.named(spec['question'], otherwise='program')} results.csv", "every run in a table"))


def warned(no, spec):
    if no:
        print(terminal.wrapped("Careful: " + no), flush=True)
    if spec.get("prediction") == shape.NOTHING:
        print(terminal.wrapped('There’s no prediction. Add "prediction" to the file before it runs, or no one can tell later what you expected.'), flush=True)


def play_all(a, spec, told):
    """An experiment with agents together."""
    if a.stop:
        return print(experiment.halted(spec))
    if a.table:
        with mistakes(ValueError):
            experiment.file_of(spec["name"], spec); print(experiment.table(spec, a.all))      # its labels as the file has them now
            return experiment.save(spec, a.save) if a.save else None
    try_ = a.try_ is not None; at_once = a.at_once or settings.START["at_once"]
    with mistakes(ValueError, sandbox.Busy):
        spec = capped(spec, a.usd); runs = experiment.configs(spec); part = {**spec, "seeds": spec["seeds"][:a.try_ or 1]} if try_ else spec; mine = experiment.configs(part); began = time.monotonic()
        if experiment.made_up(spec):
            stream.unsent(a)
        says, calls = size("agents", spec, len(mine)); print(terminal.bold(spec["question"]) + f"\n{says}" + (f"\nIts name here: {terminal.slug(spec['name'])}" if a.title and terminal.slug(a.title) != a.title else ""), flush=True)
        warned(program.hopeless(spec, experiment.LOOKED, "posts per turn"), spec); had = experiment.rounds(part); sure(calls, a, bool(had)); experiment.changed(spec); checked(runs.values()); before = {n for n, r in had.items() if r >= spec["rounds"]}
        if try_ and (m := str(spec.get("main"))).startswith("score kept by a tool") and experiment.shown(spec, m) == m:
            print(terminal.wrapped(f'The file doesn’t say what the score counts. Give it a name that people read: "names": {{"{m}": "right answers given up"}}'))
        for v, says in experiment.differs(spec).items():
            print(terminal.wrapped(f"{v}: " + ("; ".join(x.removeprefix("features.") for x in says[:6]) + f" and {len(says) - 6} more" * (len(says) > 6) or "nothing differs"), "  ", "      "))
        to = sent(a, mine); print(flush=True)
        failed = experiment.start(part, at_once, to); experiment.file_of(spec["name"], spec); late(mine, to, before)
        print("\n" + terminal.folded(experiment.table(part, a.all)))
        if a.save:
            experiment.save(part, a.save)
    over = {n for n, r in experiment.rounds(part).items() if r >= spec["rounds"]} - before; left = len(runs) - len(mine)
    if try_ and over and left:
        spent = sum(cost(n) for n in over) / len(over); print(f"\n{left} runs are left: {experiment.span((time.monotonic() - began) / len(over) * left)}" + (f" and ${spent * left:,.2f}" if spent else "") + ". The same command without --try continues from here.")
    broken(failed); name = terminal.slug(spec["name"])
    terminal.after((f"show {terminal.quoted(terminal.called(*next(iter(mine.items()))))}", "what happened in one of the runs"), *([(f"{told.removesuffix(' --mock')} --try", "the real models, one run of each first")] if a.mock else [(told, "all of it")] if try_ else [(f"save {terminal.quoted(name)} results.csv", "every run, with all measures")]))


def late(runs, to, before):
    """Runs that were finished here before somebody wanted them shown go now."""
    if to == ["--local"]:
        return
    for n in before & set(runs):
        try:
            there = "run" in json.loads((run_dir(n) / "stream.json").read_text())
        except (OSError, ValueError):
            there = False
        if not there and not stream.why_not(n):
            try:
                stream.Stream(n, access=to[0][2:]).send(over=True)
            except Exception as e:                      # nothing that goes wrong there touches what is here
                return print(f"Runs that finished earlier aren't sent: {e}")


def cost(name):
    d = connect(run_dir(name) / "run.db", readonly=True)
    try:
        return d.execute("SELECT SUM(cost_usd) FROM responses").fetchone()[0] or 0
    finally:
        d.close()


class Deaf(Exception):
    """No model has ever answered in this run."""


def as_guest(name):
    """model-experiments publish NAME --guest: the numbers of an experiment of any kind, and no log."""
    site, kept = stream.SITE, engine.DATA / "guest-links.json"; links = json.loads(kept.read_text()) if kept.exists() else {}
    t = terminal.find(name, ("agents", "models", "program"))
    if t and t.part:
        sys.exit(f"{t.says} is part of an experiment, and without an account the numbers of the whole experiment are sent: {ME} publish {terminal.quoted(t.says.split('/')[0])} --guest")
    name = t.name if t else name
    if link := links.get(name):
        sys.exit(f"It was already sent. Your private link, to delete it or to take it into an account:\n{link}")
    folder, test = engine.DATA / "programs" / os.path.basename(name), engine.DATA / "tests" / os.path.basename(name) / "test.db"
    with mistakes(ValueError, RuntimeError, OSError):
        if (folder / "experiment.json").exists():
            spec = json.loads((folder / "experiment.json").read_text()); spec, runs = {k: v for k, v in spec.items() if k != "command"}, program.results(spec, folder)      # the command can name folders of this computer
            spec.update(arms={a: {k: v for k, v in x.items() if "/" not in str(v)} for a, x in spec["arms"].items()})
        elif test.exists():
            d = trial.connect(test, readonly=True)
            try:
                if any(m["provider"] == "mock" for m in trial.spec_of(d)["models"]):
                    raise ValueError("Its answers are made up, so there's nothing to show")
                spec, runs = trial.numbers(d)
            finally:
                d.close()
        elif plan := experiment.file_of(name):
            if experiment.made_up(plan):
                raise ValueError("Its agents are made up, so there's nothing to show")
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


def one_run(a, name, cfg, fresh=False):
    """One run of agents: new with cfg, or on from where it is. fresh: a person started it from a file, so what it will take is said first."""
    part = os.environ.get(experiment.PART)
    with mistakes(ValueError):
        d = run_dir(name); had = (d / "config.json").exists(); stop = d / "stop"
        if cfg and a.usd is not None and (paid := sorted({x["provider"] for x in cfg["agents"]} - {"mock", "local", "claude-plan"})):
            cfg = {**cfg, "caps": {**(cfg.get("caps") or {}), "usd": {**{p: a.usd / len(paid) for p in paid}, **((cfg.get("caps") or {}).get("usd") or {})}}}
        elif a.usd is not None and not cfg:
            raise ValueError("what a run may cost is one of its settings, and this one has already started. A new run can have a higher cap")
        if had and not part and (no := ended(name)):
            raise ValueError(no)
        if had and a.rounds and (end := engine.bound(cfg_ := json.loads((d / "config.json").read_text()))) and terminal.state(name, cfg_)[0]:
            says = terminal.called(name, cfg_); raise ValueError(engine.ENDS.format(end) + (f". To see how it can go on, change something in a copy: {ME} change {says} --round {end} --message \"TEXT\"" if end > 1 else "") + f". For longer runs, start a new experiment: {ME} run FILE --rounds {2 * end} --name {terminal.slug(cfg_['experiment']['name'])}-{2 * end}")
        if fresh and not had:
            whole = engine.merged(cfg); says, calls = size("run", whole); print(f"{terminal.bold(name)}: {says}", flush=True); sure(calls, a)
        if cfg and not had:
            checked([cfg])
        try:
            run = open_run(name, cfg)
        except ValueError as e:
            if not (fresh and had):
                raise
            raise ValueError(f"“{name}” has already started, but its file has changed since: {program.changes(json.loads((d / 'config.json').read_text()), json.loads(json.dumps(engine.merged(cfg))))}. Undo that, or start this one under a new name: {ME} run {a.name} --name {name}-2") from e
    if had and not part:
        stop.unlink(missing_ok=True)                    # whoever starts it wants it to go on
    if a.rounds is None and wealth.finished(run.db, run.cfg["max_rounds"] or 10 ** 9):
        print(f"{terminal.called(name, run.cfg)} is finished, {terminal.many(wealth.last_round(run.db), 'round')}"); return terminal.after((f"show {name}", "what happened"), *([(f"run {name} --rounds 5", "play 5 rounds more")] if not engine.bound(run.cfg) else []))
    if had:
        ready({(x["provider"], x["model"]) for x in run.cfg["agents"]})
        if n := wealth.last_round(run.db):
            print(f"Continuing after round {n}", flush=True)
    asks = "SELECT COUNT(*), COALESCE(SUM(status='ok'), 0), MAX(CASE WHEN status<>'ok' THEN error END) FROM responses"; line = experiment.Line(); most = run.cfg["max_rounds"]
    def heard():                                        # a run in which nothing answers would pass with all agents asleep, and look finished
        n, ok, why = run.db.execute(asks).fetchone()
        if n and not ok:
            raise Deaf(why)
    def log(n):
        heard(); line.show(f"round {n}" + f" of {most}" * bool(most)) if line.there else print(f"{time.strftime('%H:%M:%S')} round {n}", flush=True)
    if any(x["provider"] == "claude-plan" for x in run.cfg["agents"]) and "experiment" not in run.cfg and importlib.util.find_spec(__package__ + ".claude_plan"):
        from .claude_plan import runs_ahead
        print(runs_ahead({name: run.cfg}, engine.DATA, a.rounds), flush=True)
    live, over = None, False
    if all(x["provider"] != "mock" for x in run.cfg["agents"]) and (to := where(a)) != "local":
        if why := stream.why_not(name):
            print(f"Not sent: {why}")
        else:
            live = stream.Stream(name, access=to).start()
    says = terminal.called(name, run.cfg)
    try:
        while True:
            try:
                r = run.run(a.rounds, log=log); heard()
                break
            except (providers.LimitReached, sandbox.SandboxUnavailable) as e:
                if not a.wait or isinstance(e, providers.Spent):
                    raise
                line.say(f"{time.strftime('%H:%M:%S')} waiting: {e}")
                for _ in range(120):
                    if run.stop_file.exists(): break
                    time.sleep(1)
        over = wealth.finished(run.db, most or 10 ** 9); line.show(""); print(f"Finished round {r}" + f" of {most}" * bool(most and most >= r))
        spent, lost = cost(name), run.db.execute("SELECT COUNT(*) FROM done WHERE outcome='asleep'").fetchone()[0]
        if spent or lost:
            print(", ".join([*([f"${spent:,.2f} spent"] if spent else []), *([terminal.without(lost, run.cfg)] if lost else [])]))
        if "experiment" not in run.cfg:
            terminal.after((f"show {name}", "what the agents said and did"), *([(f'change {name} --round 2 --message "TEXT"', "go back and change one thing")] if r > 1 else []))
    except Deaf as e:
        line.show(""); sys.exit(f"Stopped: no model has answered yet. The last error: {e}. Fix that, and use a new name for the run, because its first round is lost")
    except Stopped as e:
        line.show(""); sys.exit(f"Stopped: {e}" + f". Go on with: {ME} run {says}" * (not part))      # a run of an experiment goes on with all of it
    except providers.Spent as e:
        line.show(""); sys.exit(f"Stopped: {e}. The cap is one of the run's settings and can't change. A new run can have a higher one.")
    except providers.LimitReached as e:
        line.show(""); sys.exit(f"Paused: {e}. Continue later with: {ME} run {says}")
    except sandbox.SandboxUnavailable as e:
        line.show(""); sys.exit(f"Paused: agents' programs only run in the sandbox, and it isn't there. Is Docker installed and running? Agents that don't write programs don't need it: --set code=false. {e}")
    finally:
        if live:
            live.stop(over)


def ended(name):
    """Why a run must not go on, or None. The site's own computer knows which are public (__main__.py)."""


def writable(file, takes):
    """Whether a table can be written there. Returns what to say if a file stands there already."""
    if os.path.splitext(file)[1].lower() not in takes:
        raise ValueError(f"the ending of the file says how it is written: {', '.join(takes[:-1])} or {takes[-1]}")
    if (up := os.path.dirname(file)) and not os.path.isdir(up):
        raise ValueError(f"there is no folder {up}")
    return " (in place of the file that was there)" if os.path.exists(file) else ""


def save(a):
    """save NAME FILE: what it is written as goes by the ending of the file."""
    t = terminal.found(a.name, verb="save"); says = terminal.quoted(t.says); d = t.at if t.kind == "run" else None
    file = a.file or (t.kind == "run" and str(d / f"{t.name}.eval" if a.inspect else d / "export")) or sys.exit(f"Say which file: {ME} save {says} results.csv")
    end = ".eval" if a.inspect else os.path.splitext(file)[1].lower(); takes = {"run": (".csv", ".jsonl", ".json", ".eval", ".db"), "models": (".csv", ".jsonl", ".json", ".db")}.get(t.kind, (".csv", ".jsonl", ".json"))
    arm, number = t.part or (None, None)
    with mistakes(ValueError):
        if t.kind == "run" and not a.file and not a.inspect:
            export(connect(d / "run.db", readonly=True), d / "export"); return print(f"{len(list((d / 'export').glob('*')))} files in {d / 'export'}")
        if end not in takes:
            raise ValueError(f"the ending of the file says how it is written: {', '.join(takes[:-1])} or {takes[-1]}" + (". An .eval or .db file holds one run" if end in (".eval", ".db") else "") + f". Such as: {ME} save {says} results.csv")
        again = writable(file, (*takes, ""))
        if end == ".json":                              # the experiment itself, to start it again or to change it
            if os.path.exists(file):
                raise ValueError(f"{file} already exists. Choose another name")
            if not (spec := terminal.spec_of(t) if t.kind == "models" else t.spec):
                raise ValueError(f"the file of {t.says} isn't saved here")
            if t.kind == "run":
                if "experiment" in spec or spec.get("shift"):
                    raise ValueError("this run is part of something larger, so its settings alone can't be used as a file to start from" + (f". Save that: {ME} save {terminal.slug(spec['experiment']['name'])} {file}" if "experiment" in spec else ""))
            pathlib.Path(file).write_text(json.dumps(shape.shown(spec), indent=2, ensure_ascii=False) + "\n"); return print(f"The experiment is in {file}. Start it with: {ME} run {file} --name NAME" + (f"\nIts command runs in the folder of the file, and was started in {json.loads(f.read_text())['folder']}" if t.kind == "program" and (f := t.at / "from.json").exists() else ""))
        if end == ".eval":
            from . import scout
            return print(f"{scout.write(connect(d / 'run.db', readonly=True), t.name, pathlib.Path(file))} turns in {file}{again}")
        if end == ".db":
            old, new = sqlite3.connect((d / "run.db" if d else t.at).as_uri() + "?mode=ro", uri=True), sqlite3.connect(file)
            with contextlib.closing(old), contextlib.closing(new):
                old.backup(new)
            return print(f"The whole log, as SQLite: {file}{again}")
        if t.kind == "run":
            db = connect(d / "run.db", readonly=True); rows = [dict(r) for r in db.execute("SELECT x.round, x.agent, n.name, a.model, x.type, x.ok, x.args, x.result FROM actions x JOIN agents a ON a.id=x.agent LEFT JOIN names n ON n.agent=x.agent ORDER BY x.id")]; db.close(); program.table_to(file, rows); print(f"{terminal.many(len(rows), 'action')} in {file}{again}")
        elif t.kind == "agents":
            if not t.spec:
                raise ValueError(f"the file of {t.says} isn't saved here, so its runs can't be compared")
            experiment.save(t.spec, file, arm); print(f"Every finished run{f' of “{arm}”' if arm else ''} with all measures: {file}{again}")
        elif t.kind == "models":
            db = trial.connect(t.at, readonly=True); trial.save(db, file, arm, number); db.close(); print(f"Every answer{f' of {t.says}' if arm else ''}: {file}{again}")
        else:
            program.save(t.spec, [r for r in program.results(t.spec, t.at) if arm in (None, r["arm"]) and number in (None, r["seed"])], file); print(f"Every run{f' of {t.says}' if arm else ''}: {file}{again}")


def stop(name):
    """stop NAME, for everything that can be under way."""
    t = terminal.found(name, verb="stop"); on = f"Go on with: {ME} run {terminal.quoted(t.says)}"
    if t.kind == "models":
        said = trial.halted(t.at)
    elif t.kind == "program":
        said = program.halted(t.at)
    elif t.kind == "agents" and "/" not in t.says and t.spec:
        said = experiment.halted(t.spec)
    else:
        todo = [n for n, c in (t.of if t.kind == "agents" else [(t.name, t.spec)]) if not terminal.state(n, c)[0]]
        for n in todo:
            (engine.DATA / n / "stop").write_text("stopped by hand")
        said = f"{t.says} will stop once the current calls are done" if todo else f"{t.says} is finished, so there's nothing to stop"
        if todo and t.kind == "agents":
            on = f"Go on with: {ME} run {terminal.slug(t.name)}"
    print(said.partition(". ")[0] + (f". {on}" if "stop" in said and "nothing" not in said.lower() else ""))


def publish(a):
    """publish NAME: what is finished, of every kind."""
    t = terminal.found(a.name, verb="publish")
    if t.kind == "program":
        return play(asked(["run", f"programs/{t.name}", "--publish", "--" + stream.shown(a)]))
    if no := stream.lacks():
        sys.exit(f"To show it, this needs {no}")
    if no := stream.away():
        sys.exit(no)
    of = [] if t.kind == "models" else [n for n, c in (t.of if t.kind == "agents" else [(t.name, t.spec)]) if t.kind == "run" or terminal.state(n, c)[0]]
    if t.kind != "models" and not of:
        sys.exit("No run of it is finished yet")
    why = stream.hush([(m["provider"], m["model"]) for m in trial.asked(terminal.spec_of(t))], "") if t.kind == "models" else next(filter(None, map(stream.why_not, of)), None); reviewed = False
    if why and "OpenAI" in why:
        print(f"OpenAI's rules ask you to look through what its models wrote before you publish it.\nAll of it as text: {ME} " + (f"save {terminal.quoted(t.says)} answers.csv" if t.kind == "models" else f"show {terminal.quoted(terminal.called(of[0], json.loads((run_dir(of[0]) / 'config.json').read_text())))} --all"))
        reviewed = sys.stdin.isatty() and input("I have looked through it. Type yes: ").strip().lower() == "yes"; why = None if reviewed else "nothing was sent"
    elif why and "Claude plan" in why and why != stream.NO_EMAIL:      # its prompts named the owner, and every row is cleaned of that before it leaves
        print("Your email address, name, folders and keys are taken out of everything that is sent."); why = None
    if why:
        sys.exit(why[0].upper() + why[1:])
    if t.kind == "models":
        d = trial.connect(t.at, readonly=True); done, all_ = trial.progress(d, trial.spec_of(d)); d.close(); s = stream.Answers(t.at.parent, access=stream.shown(a), reviewed=reviewed); s.stop(done >= all_)
        return
    for n in of:
        s = stream.Stream(n, access=stream.shown(a), title=a.title if len(of) == 1 else None, reviewed=reviewed); k = s.send(over=True); print(f"{k} rows sent. To see at {s.link}{s.until}")


def look(a):
    """help: a command, a topic, or a word that is looked up."""
    words = a.words; word = words[0] if words else None
    if not words:
        return print(terminal.overview())
    if word == "commands" and len(words) == 1:
        return print(terminal.overview() + "\n\n" + terminal.more())
    if word == "more":
        return print(terminal.more())
    if word in ("file", "files", "format", "experiment"):
        return print(terminal.FILES)
    if word == "settings" and len(words) == 1:
        return terminal.all_settings()
    if word == "measures" or words == ["settings", "measures"]:
        return terminal.all_measures()
    if word == "models":
        return terminal.known(" ".join(words[1:]) or None, a.all, missing)
    if word == "settings":
        words = words[1:]; word = words[0]
    subs = parser().commands
    if len(words) == 1 and word in subs:
        return subs[word].print_help()
    file = words.pop() if len(words) > 1 and (os.path.isfile(words[-1]) or terminal.find(words[-1])) else None
    with mistakes(ValueError):
        terminal.look_up(" ".join(words), file, a.all, missing)


def parser():
    ap = terminal.Parser(prog=ME); sub = ap.add_subparsers(dest="cmd", required=True); ap.commands = sub.choices; every = {**terminal.COMMANDS, **terminal.MORE}; quiet = argparse.SUPPRESS
    def add(name):
        what, says, _ = every[name]; p = sub.add_parser(name, prog=f"{ME} {name}", help=says, description=says[0].upper() + says[1:] + "."); return p
    p = add("run"); p.add_argument("name", metavar="FILE|NAME", help="the file of something new, or the name of what is here")
    p.add_argument("--try", dest="try_", type=int, metavar="N", help="only the first run of each variant (or N of them), and what the rest would take. For models: 3 answers"); p.add_argument("--mock", action="store_true", help="made-up models: free, to see that the file works")
    p.add_argument("--set", action="append", metavar="NAME=VALUE", help="another value for a setting, such as memory_chars=500. As often as you like"); p.add_argument("--rounds", type=whole, metavar="N", help="how many rounds. For a run that has begun: how many more to play now"); p.add_argument("--runs", type=whole, metavar="N", help="how many runs of each variant, or answers to each prompt"); p.add_argument("--name", dest="title", metavar="NAME", help="its name on this computer. If left out: the file's name")
    p.add_argument("--usd", type=dollars, metavar="DOLLARS", help=f"the most it can cost in total ({trial.USD:g} for models on their own)"); p.add_argument("--at-once", type=whole, metavar="N", help=f"how many side by side ({settings.START['at_once']}; programs 1)"); p.add_argument("--save", metavar="FILE", help="also write the results as .csv or .jsonl"); p.add_argument("--all", action="store_true", help="every measure in the table")
    p.add_argument("--wait", action="store_true", help="at a provider's limit, wait and then continue automatically"); p.add_argument("--yes", action="store_true", help=f"no question before more than {BIG:,} calls"); program.choice(p)
    g = p.add_argument_group("models on their own"); g.add_argument("--end", metavar="REASON", help="end it early, permanently: only complete rounds count"); g.add_argument("--reviewed", action="store_true", help="you have looked through what OpenAI's models wrote")
    g = p.add_argument_group("programs"); g.add_argument("--gpus", metavar="LIST", help="such as 0,1,2,3, or all: each run gets its own"); g.add_argument("--gpus-each", type=whole, default=1, metavar="N", help="how many of them each run needs (1)"); g.add_argument("--slurm", nargs="?", const="", metavar="OPTIONS", help='print a job for a cluster, such as --slurm="--gpus=1 --time=2:00:00"')
    g.add_argument("--job", type=int, metavar="N", help="only the run of this number, from 0"); g.add_argument("--only-variant", "--only-arm", dest="only_arm", metavar="NAME", help="only this variant"); g.add_argument("--only-seed", type=int, metavar="N", help="only this seed")
    for x in ("--table", "--stop", "--publish"):        # what show, stop and publish do
        p.add_argument(x, action="store_true", help=quiet)
    p.add_argument("--config", metavar="FILE", help=quiet)
    p = add("show"); p.add_argument("name", nargs="?", metavar="NAME", help="an experiment, a run such as first/usual/1, or the beginning of a name"); p.add_argument("other", nargs="?", metavar="NAME", help="a second one to compare it with: two runs of agents, or two experiments of the same kind"); p.add_argument("--round", type=whole, metavar="N", help="everything that was done in this round"); p.add_argument("--agent", metavar="AGENT", help="only this one, by number or name")
    p.add_argument("--prompt", action="store_true", help="what the agent was told, word for word, with --round and --agent"); p.add_argument("--all", action="store_true", help="all rounds of a run, or every measure of an experiment")
    p = add("change"); p.add_argument("name", metavar="RUN", help="a run of agents, such as first/usual/1"); p.add_argument("--message", metavar="TEXT", help="the change: everyone gets this message from the human, at the start of --round"); p.add_argument("--round", type=whole, metavar="N", help="the round to go back to, from 2"); p.add_argument("--without-post", type=whole, metavar="POST", help="the change: the post with this number never existed. It goes back to the round after the post")
    p.add_argument("--rounds", type=whole, default=settings.START["on"], metavar="N", help=f"how many rounds to play from there ({settings.START['on']})"); p.add_argument("--each", type=whole, metavar="N", help=f"how many runs with the change, and as many without it ({EACH}; with fewer than 7 nothing can come out clear)"); p.add_argument("--prediction", metavar="TEXT", help="what you expect, written down before anything runs"); p.add_argument("--measure", metavar="MEASURE", help="the measure that decides, such as \"posts per turn\""); p.add_argument("--name", dest="title", metavar="NAME", help="what the copy is called here")
    p.add_argument("--usd", type=dollars, default=0, metavar="DOLLARS", help="the most that all of it may cost"); p.add_argument("--at-once", type=whole, default=settings.START["at_once"], metavar="N", help=f"how many side by side ({settings.START['at_once']})"); program.choice(p)
    p = add("save"); p.add_argument("name", metavar="NAME", help="an experiment, one of its variants, or a run such as first/usual/1"); p.add_argument("file", nargs="?", metavar="FILE", help=".csv or .jsonl: every run, answer or action in a row. .json: the experiment, to start it again. .eval: one run for Inspect. .db: the whole log. Without one: every table of a run as files"); p.add_argument("--inspect", action="store_true", help=quiet)
    add("stop").add_argument("name", metavar="NAME", help="an experiment or a run")
    p = add("help"); p.add_argument("words", nargs="*", metavar="WORD", help="more, file, settings, measures, models, a command, or any word. With a file, an experiment or a run at the end: the value there"); p.add_argument("--all", action="store_true", help="everything that fits, including older models")
    p = add("say"); p.add_argument("name", metavar="RUN", help="a run of agents that belongs to no experiment"); p.add_argument("text", metavar="TEXT"); p.add_argument("--to", type=whole, metavar="AGENT", help="only to the agent with this number")
    if INSTALLED:
        add("examples").add_argument("folder", nargs="?", default=".", metavar="FOLDER", help="where to put them. If left out: the folder you're in")
    box = add("build-sandbox"); box.add_argument("--browser", action="store_true", help="also the one in which agents open the pages they make, about 1.4 GB"); box.add_argument("--lean", action="store_true", help="also the one that checks proofs, about 3.5 GB"); box.add_argument("--computer", action="store_true", help="also the computer that agents can have for themselves, several GB")
    p = add("servers"); p.description += " A model on one is called MODEL@NAME."; p.add_argument("do", choices=("add", "remove", "list"), nargs="?", default="list"); p.add_argument("name", nargs="?", metavar="NAME"); p.add_argument("url", nargs="?", metavar="ADDRESS")
    p.add_argument("--key-env", metavar="VARIABLE", help="the environment variable that holds its key"); p.add_argument("--settings", metavar="JSON", help="sent with every call to it, unless a run says otherwise")
    stream.options(add("share")); connect_.options(add("connect"))
    p = add("publish"); p.add_argument("name", metavar="NAME"); p.add_argument("--title", help="for one run"); program.choice(p, ("public", "private")).add_argument("--guest", dest="share", action="store_const", const="guest", help=program.GUEST)
    from . import bring
    bring.options(add("bring")); hub.options(add("hub"))
    return ap


def asked(argv):
    """What somebody typed, or None for the overview."""
    ap = parser(); argv = list(argv)
    if not argv or argv[0] in ("-h", "--help", "help") and len(argv) == 1:
        return None
    if argv[0] == "-h" or argv[0] == "--help":
        argv[0] = "help"
    if not argv[0].startswith("-") and argv[0] not in ap.commands:
        terminal.no_such(argv[0], list(ap.commands))
    if argv[0] == "run":                                # --try takes a number or none, and a file may stand behind it
        if any(x == "--try=0" or x == "--try" and argv[i + 1:i + 2] == ["0"] for i, x in enumerate(argv)):
            ap.commands[argv[0]].error("--try takes a whole number from 1, or none")
        argv = [x if x != "--try" or i + 1 < len(argv) and argv[i + 1].isdigit() else "--try=0" for i, x in enumerate(argv)]
    a, more = ap.parse_known_args(argv)
    if more:
        ap.commands[a.cmd].unknown(more)
    return a


def command(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "-V", "version"):
        return print(VERSION)
    if not (a := asked(argv)):
        return print(terminal.overview())
    if a.cmd == "help":
        return look(a)
    if a.cmd == "show":
        return terminal.show(a)
    if a.cmd == "run":
        return play(a)
    if a.cmd == "save":
        return save(a)
    if a.cmd == "stop":
        return stop(a.name)
    if a.cmd == "build-sandbox":
        with mistakes():
            print(sandbox.build())
            for part in ("lean", "computer"):
                if getattr(a, part):
                    print(importlib.import_module(f".{part}", __package__).build())
            if a.browser:
                from . import pages
                print(pages.build())
        return
    if a.cmd == "examples":
        with mistakes():
            return terminal.unpack(a.folder)
    if a.cmd == "share":
        return stream.share(a.to)
    if a.cmd == "connect":
        return connect_.main(a)
    if a.cmd == "hub":
        return hub.main(a, stream.key_(), stream.SITE)
    if a.cmd == "servers":
        return my_servers(a)
    if a.cmd == "bring":
        from . import bring
        return bring.main(a, stream.SITE, stream.key_())
    if a.cmd == "publish":
        return as_guest(a.name) if a.share == "guest" else publish(a)
    if a.cmd == "change" and a.message is None and a.without_post is None:
        sys.exit(f'Say what to change: --message "TEXT" --round 3, or --without-post POST\nExample: {ME} {terminal.COMMANDS["change"][2][0]}')
    a.name = terminal.found(a.name, ("run",), a.cmd).name
    if a.cmd == "change":
        return what_if(a)
    tell(a.name, a.text, a.to)


if __name__ == "__main__":
    main()
