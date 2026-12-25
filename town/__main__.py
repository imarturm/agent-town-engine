"""python -m town <command>: towns on your own computer. This is the whole command line of the open engine."""
import argparse, json, os, re, sys, time, urllib.parse

from . import models, providers, remote, sandbox, stream
from .db import connect, export, insert
from .engine import Stopped, open_town, run_dir


class Local(remote.ChatAPI):
    """Models on this computer, behind any program with the usual chat address, such as Ollama, LM Studio or llama.cpp."""
    id, label, real_money = "local", "This computer", False

    def __init__(self, cfg):
        self._base, self._http = os.environ.get("TOWN_LOCAL_MODEL", "http://127.0.0.1:11434/v1").rstrip("/"), remote.httpx2.Client(trust_env=False, timeout=remote.httpx2.Timeout(1800, connect=10))

    def complete(self, model, settings, system, prompt, meta=None):
        most = min(settings.get("max_tokens", remote.MAX_TOKENS), remote.MAX_TOKENS)
        r = self._send("POST", self.path, {"model": model, "max_tokens": most, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}, 0, remote.Secret("this-computer"))
        try:
            text, think, usage, stop = self.read(r)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            raise remote.fail(providers.Down, "This computer: unreadable answer")
        think = think or (r["choices"][0]["message"].get("reasoning") or "")
        return providers.Response(text, think, "raw" if think else "none", str(r.get("model") or model), {**usage, "stop_reason": stop}, 0.0, "")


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
    Any other needs its price, so that the limit holds: TOWN_BEDROCK_MODELS="qwen.qwen3-32b-v1:0=0.15/0.60, ..." in US dollars for a million
    tokens in and out. TOWN_BEDROCK_PREFIX keeps Claude in one part of the world (us, eu, jp, au), for a tenth more."""
    id, env, longest = "bedrock", "AWS_BEARER_TOKEN_BEDROCK", 8000      # keys that last for hours are long
    DATED = {"claude-opus-4-6": "-v1", "claude-haiku-4-5": "-20251001-v1:0", "claude-opus-4-5": "-20251101-v1:0"}
    STOPS = dict(content_filtered="refusal", guardrail_intervened="refusal", malformed_model_output="failed", malformed_tool_use="failed")

    def __init__(self, cfg, key=None, _base=None):
        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
        self.near = os.environ.get("TOWN_BEDROCK_PREFIX") or "global"
        if not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", region) or self.near not in ("global", "us", "eu", "jp", "au"):
            raise ValueError("AWS_REGION must be a region such as us-east-1, and TOWN_BEDROCK_PREFIX one of global, us, eu, jp, au")
        for m, a, b in prices(os.environ.get("TOWN_BEDROCK_MODELS", "")):
            models.CATALOG["bedrock"]["models"][m] = {**models._free(m, m), "in": a, "out": b, "cache_read": a, "cache_write": a}
        super().__init__(cfg, key, _base or f"https://bedrock-runtime.{region}.amazonaws.com")

    def where(self, model):
        name = f"{self.near}.anthropic.{model}{self.DATED.get(model, '')}" if model in models.CATALOG["anthropic"]["models"] else model
        return f"/model/{urllib.parse.quote(name, safe='')}/converse"

    def body(self, model, effort, most, system, prompt):
        claude = model in models.CATALOG["anthropic"]["models"]
        old = claude and models.find(self.id, model).get("budget")
        more = {"thinking": {"type": "enabled", "budget_tokens": max(1024, most // 2)} if old else {"type": "adaptive", "display": "summarized"}, **({"output_config": {"effort": effort}} if effort else {})} if claude else None
        return {"system": [{"text": system}], "messages": [{"role": "user", "content": [{"text": prompt}]}], "inferenceConfig": {"maxTokens": most}, **({"additionalModelRequestFields": more} if more else {})}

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
            raise ValueError("TOWN_BEDROCK_MODELS takes MODEL=DOLLARS IN/DOLLARS OUT for a million tokens, with commas between models")
        out.append((m[1], float(m[2]), float(m[3])))
    return out


models.CATALOG["bedrock"] = {"label": "Amazon Bedrock", "models": dict(models.CATALOG["anthropic"]["models"])}
models.CATALOG["azure"] = {**models.CATALOG["openai"], "label": "Azure OpenAI"}      # here alone: the site takes OpenAI's own keys
remote.PROVIDERS.update(local=Local, azure=Azure, bedrock=Bedrock)


def main():
    ap = argparse.ArgumentParser(prog="python -m town")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build-sandbox", help="build the sealed box that agents' programs run in (needs Docker)")
    p = sub.add_parser("run", help="start a town from a settings file, or go on with one")
    p.add_argument("name"); p.add_argument("--config"); p.add_argument("--rounds", type=int)
    p.add_argument("--private", action="store_true", help="stream it so that only you can open it"); p.add_argument("--no-stream", action="store_true", help="send nothing this time"); p.add_argument("--wait", action="store_true", help="when a limit is reached, wait and go on by itself")
    for c, h in (("stop", "stop a town between two calls"), ("resume", "let it go on (then use run)"), ("export", "write its log as JSONL files")):
        sub.add_parser(c, help=h).add_argument("name")
    p = sub.add_parser("say", help="write to the agents"); p.add_argument("name"); p.add_argument("text"); p.add_argument("--to", type=int)
    p = sub.add_parser("experiment", help="run every arm of an experiment file as towns side by side, and compare them"); p.add_argument("file"); p.add_argument("--at-once", type=int, default=2); p.add_argument("--table", action="store_true", help="only print the comparison so far")
    p = sub.add_parser("publish", help="show a town at Agent Town after its end"); p.add_argument("name"); p.add_argument("--title"); p.add_argument("--private", action="store_true")
    p = sub.add_parser("stream", help="whether your towns are shown at Agent Town while they run"); p.add_argument("to", choices=("on", "off", "show"), nargs="?", default="show")
    a = ap.parse_args()

    if a.cmd == "build-sandbox":
        return print(sandbox.build())
    if a.cmd == "stream":
        if a.to != "show":
            stream.settings(stream=a.to == "on")
        have = stream.settings()
        return print(f"Streaming is {'on' if have.get('stream') else 'off'}" + ("" if have.get("key") or os.environ.get("TOWN_KEY") or not have.get("stream") else f". It needs a key from {stream.SITE}/account: set TOWN_KEY"))
    if a.cmd == "experiment":
        from . import experiment
        spec = json.load(open(a.file))
        if not a.table:
            stream.ask(); experiment.start(spec, a.at_once)      # asked here, because its towns run without a keyboard
        return print(experiment.table(spec))
    d = run_dir(a.name)
    if a.cmd == "run":
        town = open_town(a.name, json.load(open(a.config)) if a.config else None)
        live, over = None, False
        if not a.no_stream and stream.ask():
            why = stream.why_not(a.name)
            if why:
                print(f"Not streamed: {why}")
            else:
                live = stream.Stream(a.name, access="private" if a.private else "public").start()
        try:
            while True:
                try:
                    r = town.run(a.rounds, log=lambda n: print(f"{time.strftime('%H:%M:%S')} round {n}", flush=True))
                    break
                except (providers.LimitReached, sandbox.SandboxUnavailable) as e:
                    if not a.wait:
                        raise
                    print(f"{time.strftime('%H:%M:%S')} waiting: {e}", flush=True)
                    for _ in range(120):
                        if town.stop_file.exists(): break
                        time.sleep(1)
            over = bool(town.cfg["max_rounds"]) and r >= town.cfg["max_rounds"]
            print(f"Finished round {r}")
        except Stopped as e:
            sys.exit(f"Stopped: {e}. Go on with: python -m town resume {a.name}")
        except providers.LimitReached as e:
            sys.exit(f"Paused: {e}. Run the same command later to go on.")
        except sandbox.SandboxUnavailable as e:
            sys.exit(f"Paused: agents' programs run only in the sandbox, and it is not there. {e}")
        finally:
            if live:
                live.stop(over)
        return
    if not (d / "town.db").exists():
        sys.exit(f"There is no town named {a.name}")
    if a.cmd == "stop":
        (d / "stop").write_text("stopped by hand")
    elif a.cmd == "resume":
        (d / "stop").unlink(missing_ok=True)
    elif a.cmd == "say":
        insert(connect(d / "town.db"), "human_messages", to_agent=a.to, text=a.text)
    elif a.cmd == "export":
        export(connect(d / "town.db", readonly=True), d / "export"); print(d / "export")
    elif a.cmd == "publish":
        why, reviewed = stream.why_not(a.name), False
        if why and "OpenAI" in why:
            print("OpenAI's rules ask you to look through what its models wrote before you publish it.\nThe whole log as text: python -m town export " + a.name)
            reviewed = input("I have looked through it. Type yes: ").strip().lower() == "yes"
            why = None if reviewed else "nothing was sent"
        if why:
            sys.exit(why[0].upper() + why[1:])
        s = stream.Stream(a.name, access="private" if a.private else "public", title=a.title, reviewed=reviewed)
        n = s.send(over=True); print(f"{n} rows sent. {s.link}")


if __name__ == "__main__":
    main()
