"""python -m world <command>: agent runs on your own computer. This is the whole command line of the open engine."""
import argparse, contextlib, hashlib, json, os, re, shutil, sys, time, urllib.parse

from . import engine, hub, models, program, providers, remote, sandbox, stream, wealth
from .db import adopt, connect, export, insert
from .engine import Stopped, open_world, run_dir


class Local(remote.ChatAPI):
    """Open models behind any program with the usual chat address, such as Ollama, LM Studio, vLLM, SGLang or llama.cpp, on this computer or another.
    AGENT_TOWN_LOCAL_MODEL is its address, and AGENT_TOWN_LOCAL_KEY its key if it wants one. There can be any number of servers more, each with a name
    (python -m world servers add NAME ADDRESS): "llama-3.3-70b@big" is the model llama-3.3-70b on the server big."""
    id, label, real_money, shortest = "local", "This computer", False, 1
    ASK = {"temperature", "top_p", "top_k", "min_p", "seed", "stop", "presence_penalty", "frequency_penalty", "repetition_penalty", "logit_bias"}      # sent on as they are
    takes = ASK | {"effort", "max_tokens", "extra"}
    OURS = {"model", "messages", "stream", "n", "tools", "functions", "max_tokens"}

    def __init__(self, cfg):
        self._base, self.full = os.environ.get("AGENT_TOWN_LOCAL_MODEL", "http://127.0.0.1:11434/v1").rstrip("/"), set()
        self._http = remote.httpx2.Client(trust_env=False, timeout=remote.httpx2.Timeout(1800, connect=10), limits=remote.httpx2.Limits(max_connections=None))
        self.more = {k: (v, Local.at(self, v)) for k, v in servers().items()}

    def at(self, x):
        o = object.__new__(Local); o.__dict__.update(self.__dict__, _base=x["url"].rstrip("/"), full=set(), more={}); return o

    def complete(self, model, settings, system, prompt, meta=None):
        name, _, on = model.rpartition("@")
        if name and on in self.more:
            x, there = self.more[on]; return there.ask(name, {**x.get("settings", {}), **settings}, system, prompt, os.environ.get(x.get("key_env") or "") or "EMPTY", on)
        return self.ask(model, settings, system, prompt, os.environ.get("AGENT_TOWN_LOCAL_KEY") or "this-computer", None)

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
    Any other needs its price, so that the limit holds: AGENT_TOWN_BEDROCK_MODELS="qwen.qwen3-32b-v1:0=0.15/0.60, ..." in US dollars for a million
    tokens in and out. AGENT_TOWN_BEDROCK_PREFIX keeps Claude in one part of the world (us, eu, jp, au), for a tenth more."""
    id, env, longest = "bedrock", "AWS_BEARER_TOKEN_BEDROCK", 8000      # keys that last for hours are long
    DATED = {"claude-opus-4-6": "-v1", "claude-haiku-4-5": "-20251001-v1:0", "claude-opus-4-5": "-20251101-v1:0"}
    STOPS = dict(content_filtered="refusal", guardrail_intervened="refusal", malformed_model_output="failed", malformed_tool_use="failed")

    def __init__(self, cfg, key=None, _base=None):
        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
        self.near = os.environ.get("AGENT_TOWN_BEDROCK_PREFIX") or "global"
        if not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", region) or self.near not in ("global", "us", "eu", "jp", "au"):
            raise ValueError("AWS_REGION must be a region such as us-east-1, and AGENT_TOWN_BEDROCK_PREFIX one of global, us, eu, jp, au")
        for m, a, b in prices(os.environ.get("AGENT_TOWN_BEDROCK_MODELS", "")):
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
            raise ValueError("AGENT_TOWN_BEDROCK_MODELS takes MODEL=DOLLARS IN/DOLLARS OUT for a million tokens, with commas between models")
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
    experiment.start(spec, a.at_once, sent(a, experiment.configs(spec))); print(experiment.table(spec))


def sent(a, runs):
    """Where the runs of one experiment go, said once before they start, as words for the command of each."""
    to = stream.wanted(a)
    if to == "local":
        print("These runs stay on this computer.", flush=True); return ["--local"]
    why = stream.hush({(x["provider"], x["model"]) for c in runs.values() for x in c["agents"]}, "After the end: python -m world publish NAME")
    print(f"Not sent: {why}" if why else f"Shown at {stream.SITE} while they run, " + ("to everyone." if to == "public" else "only to you until you publish them."), flush=True)
    return ["--" + to]


@contextlib.contextmanager
def mistakes(*more):
    """What the person at the keyboard got wrong is said in one sentence, without the inside of the program. more: other faults that are theirs here."""
    try:
        yield
    except (FileNotFoundError, IsADirectoryError, PermissionError) as e:
        sys.exit(f"The file {e.filename} cannot be read: {e.strerror}")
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
    adopt(engine.DATA)
    try:
        command()
    except KeyboardInterrupt:
        sys.exit("\nStopped. What is finished is kept; the same command goes on from there.")


def command():
    ap = argparse.ArgumentParser(prog="python -m world")
    sub = ap.add_subparsers(dest="cmd", required=True)
    box = sub.add_parser("build-sandbox", help="build the sealed box that agents' programs run in (needs Docker)")
    box.add_argument("--lean", action="store_true", help="also the one that checks proofs, about 3.5 GB")
    box.add_argument("--browser", action="store_true", help="also the one in which agents open and play the pages they make, about 1.4 GB")
    box.add_argument("--computer", action="store_true", help="also the computer that agents of a run can have for themselves, with compilers, Blender and ffmpeg, several GB")
    p = sub.add_parser("run", help="start an agent run from a settings file, or go on with one")
    p.add_argument("name"); p.add_argument("--config"); p.add_argument("--rounds", type=rounds)
    program.choice(p); p.add_argument("--wait", action="store_true", help="when a limit is reached, wait and go on by itself")
    for c, h in (("stop", "stop a run between two calls"), ("resume", "let it go on (then use run)")):
        sub.add_parser(c, help=h).add_argument("name")
    p = sub.add_parser("export", help="write its log as JSONL files"); p.add_argument("name"); p.add_argument("--inspect", action="store_true", help="as one .eval file, for Inspect and Inspect Scout")
    p = sub.add_parser("whatif", help="take a run back to a round, change one thing, and let it go on several times with and without the change"); p.add_argument("name")
    p.add_argument("--without-post", type=int, metavar="POST", help="the change: this post had never been there"); p.add_argument("--message", help="the change: everyone gets this message from the human, in --round"); p.add_argument("--round", type=int)
    p.add_argument("--rounds", type=int, default=5, help="how far to run on"); p.add_argument("--each", type=int, default=7, help="how many futures on each side; with fewer than 7 no difference can be clear"); p.add_argument("--prediction", help="what you expect, written down before anything runs")
    p.add_argument("--usd", type=float, default=0, help="the most that all of it together may cost, for models that cost money"); p.add_argument("--at-once", type=int, default=2); program.choice(p)
    p = sub.add_parser("say", help="write to the agents"); p.add_argument("name"); p.add_argument("text"); p.add_argument("--to", type=int)
    p = sub.add_parser("experiment", help="play every arm of an experiment file as agent runs side by side, and compare them"); p.add_argument("file"); p.add_argument("--at-once", type=int, default=2); p.add_argument("--table", action="store_true", help="only print the comparison so far"); p.add_argument("--stop", action="store_true", help="stop all of it: no further run starts, and those under way stop between two calls"); program.choice(p)
    p = sub.add_parser("test", help="put the same prompts to models on their own many times and count what comes out"); p.add_argument("file"); p.add_argument("--at-once", type=int, default=2)
    program.choice(p); p.add_argument("--reviewed", action="store_true", help="you have looked through what OpenAI's models wrote"); p.add_argument("--try", dest="try_", nargs="?", type=int, const=3, metavar="N", help="first only N answers for each prompt and model (3), with a few to read and what the rest would take"); p.add_argument("--end", metavar="REASON", help="end the test early, for good, also while it runs: only complete rounds count, and its page gives your reason"); p.add_argument("--save", metavar="FILE", help="every answer as a table, .csv or .jsonl")
    p = sub.add_parser("servers", help="your own model servers, such as vLLM: a model on one is called MODEL@NAME"); p.add_argument("do", choices=("add", "remove", "list"), nargs="?", default="list"); p.add_argument("name", nargs="?"); p.add_argument("url", nargs="?")
    p.add_argument("--key-env", metavar="VARIABLE", help="the environment variable that holds its key"); p.add_argument("--settings", metavar="JSON", help="sent with every call to it, unless a run says otherwise")
    program.options(sub.add_parser("program", help="run any program of yours once for each variant and seed, such as a training run, and compare the numbers it prints"))
    from . import bring
    bring.options(sub.add_parser("bring", help="runs that Trackio, Weights & Biases or a file kept, as one experiment"))
    p = sub.add_parser("publish", help="show a run at Agent Town after its end, to everyone unless you chose private"); p.add_argument("name"); p.add_argument("--title"); program.choice(p, ("public", "private"))
    stream.options(sub.add_parser("share", help=stream.ABOUT))
    hub.options(sub.add_parser("hub", help="what Agent Town can do, from here: ask a question, propose an experiment, add a finding, search, read"))
    a = ap.parse_args()

    if a.cmd == "build-sandbox":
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
    if a.cmd == "share":
        return stream.share(a.to)
    if a.cmd == "hub":
        return hub.main(a, stream.settings().get("key"))
    if a.cmd == "servers":
        return my_servers(a)
    if a.cmd == "test":
        with mistakes():
            return stream.try_out(a)
    if a.cmd == "bring":
        return bring.main(a, stream.SITE, stream.settings().get("key"))
    if a.cmd == "program":
        with mistakes():
            return stream.program_too(a)
    if a.cmd == "experiment":
        from . import experiment
        with mistakes(ValueError, TypeError):
            spec = json.load(open(a.file)); experiment.configs(spec)
        if a.stop:
            return print(f"{len(experiment.halt(spec))} runs stop after the calls that are on their way, and no other starts. The same command without --stop goes on")
        if not a.table:
            with mistakes(sandbox.Busy):
                experiment.start(spec, a.at_once, sent(a, experiment.configs(spec)))      # asked here, because its worlds run without a keyboard
        return print(experiment.table(spec))
    with mistakes(ValueError):
        d = run_dir(a.name)
    if a.cmd == "run":
        with mistakes(ValueError):
            world = open_world(a.name, json.load(open(a.config)) if a.config else None)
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
                    r = world.run(a.rounds, log=lambda n: print(f"{time.strftime('%H:%M:%S')} round {n}", flush=True))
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
        except Stopped as e:
            sys.exit(f"Stopped: {e}. Go on with: python -m world resume {a.name}")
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
    if not (d / "world.db").exists():
        sys.exit(f"There is no run named {a.name}")
    if a.cmd == "whatif":
        return what_if(a)
    if a.cmd == "stop":
        (d / "stop").write_text("stopped by hand"); print(f"{a.name} stops after the calls that are on their way. Go on with: python -m world resume {a.name}, and then run")
    elif a.cmd == "resume":
        (d / "stop").unlink(missing_ok=True); print(f"{a.name} may go on. Start it with: python -m world run {a.name}")
    elif a.cmd == "say":
        tell(a.name, a.text, a.to)
    elif a.cmd == "export" and a.inspect:
        from . import scout
        n = scout.write(connect(d / "world.db", readonly=True), a.name, d / f"{a.name}.eval"); print(f"{n} turns in {d / (a.name + '.eval')}")
    elif a.cmd == "export":
        export(connect(d / "world.db", readonly=True), d / "export"); print(d / "export")
    elif a.cmd == "publish":
        why, reviewed = stream.why_not(a.name), False
        if why and "OpenAI" in why:
            print("OpenAI's rules ask you to look through what its models wrote before you publish it.\nThe whole log as text: python -m world export " + a.name)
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
