"""Real models. Each call is one question and one answer: no tools, no session, no files."""
import base64, json, logging, os, re, time, urllib.parse

import httpx2

from . import models
from .providers import Down, LimitReached, Provider, Response
from .settings import MOST as MOST_TOKENS, START  # noqa: F401  the most a run can set, which others take from here

MAX_TOKENS = 16_000      # reasoning and answer together, unless a run or an agent has another number
EFFORT = START["effort"]        # the same for every model, or the nearest level it has; a config may override it
SECONDS = 600            # for an answer of the usual length; a longer one gets longer
STREAMED = 32_000        # from this length on an answer is sent as it is written, so that no connection stays silent for many minutes
MAX_BYTES = 8_000_000
USUAL_PROMPT = "x" * 120_000       # assumed when a caller asks for a worst case without the prompt
# Refused content, reported as an error: the agent loses the turn, the run goes on.
REFUSED = {"safety", "recitation", "language", "prohibited_content", "spii", "blocklist", "content_blocked", "content_filter", "invalid_prompt", "1301"}
OVERLOADED = {"engine_overloaded_error", "1305"}       # sent as 429, but an outage and not the user's limit

for name in ("httpx2", "httpcore2"):
    logging.getLogger(name).setLevel(logging.WARNING)      # below this they write out addresses and headers


class KeyRejected(LimitReached):
    """The provider does not accept this key."""


class Secret:
    __slots__ = ("value",)
    def __init__(self, value): self.value = value
    def __repr__(self): return "***"
    def __reduce__(self): raise TypeError("a key is never serialized")


def fail(kind, why, cost=0.0):
    """cost: what the provider may bill although no answer arrived. It counts against the cap."""
    e = kind(why[:300])
    e.cost_usd = cost
    return e


def plain(model):
    """Drop a snapshot date: gpt-5.2-2025-12-11 is gpt-5.2."""
    return re.sub(r"-20\d\d-?\d\d-?\d\d$", "", str(model or "").removeprefix("models/"))


class KeyedAPI(Provider):
    """One provider's official endpoint over plain HTTPS. Subclasses give the wire format: body() and read()."""
    real_money = True
    id = env = base = path = ""
    listing, shortest, longest = "/models", 8, 1000
    hour = False                                         # can be told to keep a prompt for an hour, at a higher price

    def __init__(self, cfg, key=None, _base=None):       # _base is for tests alone
        for a in cfg.get("agents", []):
            if a["provider"] == self.id:
                models.find(self.id, a["model"])
        self.label = models.CATALOG[self.id]["label"]
        self._key = Secret((os.environ.get(self.env, "") if key is None else key).strip())
        self._base = _base or self.base
        # trust_env=False: no proxy, .netrc or certificate settings from the environment.
        self._http = httpx2.Client(trust_env=False, follow_redirects=False, timeout=httpx2.Timeout(SECONDS, connect=20))

    def auth(self, key):
        return {"authorization": f"Bearer {key}"}

    def worst_case_usd(self, model=None, prompt="", hour=False, most=MAX_TOKENS):
        """Pass the system text and the prompt joined. With no model: the dearest in the catalog."""
        return max(models.worst_case(self.id, m, prompt or USUAL_PROMPT, min(most, models.most(self.id, m)), hour and self.hour) for m in ([model] if model else models.CATALOG[self.id]["models"]))

    def verify(self, key=None):
        """The catalog models this key can use. Listing models is free."""
        listed = self.listed(self._send("GET", self.listing, None, 0, Secret(key.strip()) if key else self._key))
        return {m for m in models.CATALOG[self.id]["models"] if m in listed}

    def listed(self, reply):
        return {plain(m.get("id") or m.get("name")) for m in reply.get("data") or reply.get("models") or []}

    def complete(self, model, settings, system, prompt, meta=None):
        if model not in models.CATALOG[self.id]["models"]:
            raise fail(LimitReached, f"{model} is not in the {self.label} catalog")
        most = min(settings.get("max_tokens", MAX_TOKENS), models.most(self.id, model))
        effort = models.effort(self.id, model, settings.get("effort", EFFORT))
        seen = (meta or {}).get("pictures") if self.sees(model) else None
        before, hour = settings.get("before") or [], self.hour and bool(settings.get("hour"))
        size = system + "".join(b.get("raw") or b["content"] for b in before) + prompt + " " * (2000 * len(seen or ()))      # a picture of ours is well under 2,000 tokens
        ask = lambda *x: self.once(model, effort, most, system, bool(settings.get("again")), hour, *x)
        talk = settings.get("talk") if self.keeps(model) else None
        if talk and len(talk["parts"]) > 1:
            *earlier, last = talk["parts"] if self.sees(model) else [{**x, "pictures": {}} for x in talk["parts"]]
            try:
                r = ask(earlier, pieces(last) if last["pictures"] else last["content"], None, system + prompt + " " * talk["extra"])
                r.usage["earlier_replies"] = len(earlier) // 2
                return r
            except LimitReached as e:                     # it does not take its own replies back, for one because the key is another one now: nothing was done or paid, and the text says it all
                if type(e) is not LimitReached or f"{self.label} 400 " not in str(e):
                    raise
        return ask(before, prompt, seen, size)

    def once(self, model, effort, most, system, again, hour, before, prompt, seen, size):
        """One request. prompt: a text, or blocks that already have their pictures. size: a text at least as long as all that is read, for what it can cost."""
        risk = models.worst_case(self.id, model, size, most, hour)
        body = self.body(model, effort, most, system, prompt if isinstance(prompt, str) else "")
        if seen or not isinstance(prompt, str):
            self.show(body, blocks(prompt, seen) if isinstance(prompt, str) else prompt)
        if before:
            self.earlier(body, before)
        if again:
            self.keep(body, prompt, model)
        if hour:
            self.longer(body)
        if most > STREAMED:
            self.flow(body)
        reply = self._send("POST", self.where(model), body, risk, self._key, max(SECONDS, most / 25))
        if "refused" in reply:
            return Response("", "", "none", "", {"stop_reason": f"refusal: {reply['refused']}", "effort": effort}, risk, json.dumps(reply))
        try:
            text, think, usage, stop = self.read(reply)
            said = str(reply.get("model") or "").split("/")[-1]
            cost = self.price(model, usage, reply) if usage.get("output_tokens") is not None else risk
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            text = None
        if text is None:
            raise fail(Down, f"{self.label}: unreadable answer", risk)
        if stop in ("failed", "cancelled", "network_error", "insufficient_system_resource", "aborted"):
            raise fail(Down, f"{self.label}: the answer ended with {stop}", cost)
        if self.other(said, model):
            raise fail(LimitReached, f"{self.label} answered with {plain(said)} instead of {model}", cost)
        self.check(reply, cost)
        usage = {**usage, "stop_reason": stop, "effort": effort}
        return Response(text, think, self.kind(model, reply) if think else "none", said, usage, cost, json.dumps(reply))

    def other(self, said, model):
        """Did another model of this company answer?"""
        return plain(said) != model and plain(said) in models.CATALOG[self.id]["models"]

    def where(self, model):
        return self.path

    def flow(self, body):
        """Ask for the answer piece by piece, where this provider does that. collect() makes one reply of the pieces."""

    def collect(self, events):
        raise NotImplementedError

    def earlier(self, body, before):
        """Put what was said before in front of the last message: [{role, content, raw}]. raw is the reply as this provider sent it, for those that want it back whole."""
        raise NotImplementedError

    def keep(self, body, prompt, model):
        """The same agent will probably be asked again with this whole prompt and more after it: have the provider keep it, where that must be asked
        for. Keeping costs a quarter more than plain input, and each later read a tenth of it or less."""

    def sees(self, model):
        """Can this model be sent pictures here? If not, it only reads their numbers, and the rules say so."""
        return False

    def check(self, reply, cost):
        """Raises if somebody else could have changed the prompt or the answer on the way."""

    def price(self, model, usage, reply):
        return models.cost(self.id, model, usage)

    def kind(self, model, reply):
        return models.find(self.id, model)["reasoning"]

    def judge(self, status, err, reply=None):
        """(kind of exception, words) or {"refused": ...} for an error that means something else at this provider."""

    def _send(self, method, path, body, risk, secret, seconds=SECONDS):
        """Errors are raised outside the except block: the HTTP library's own exceptions hold the request, key
        included, and Python would attach them to ours."""
        if not re.fullmatch(rf"[\w.~+/=-]{{{self.shortest},{self.longest}}}", secret.value, re.ASCII):
            raise fail(KeyRejected, f"no usable {self.label} key" + ("" if secret.value else f"; set {self.env}"))
        data, status, broke, end = bytearray(), 0, None, time.monotonic() + seconds
        try:
            with self._http.stream(method, self._base + path, content=json.dumps(body).encode() if body else None,
                                   headers={"content-type": "application/json", "accept-encoding": "identity", **self.auth(secret.value)}, timeout=httpx2.Timeout(seconds, connect=20)) as r:
                status = r.status_code
                for chunk in r.iter_raw():
                    data += chunk
                    if len(data) > MAX_BYTES or time.monotonic() > end:
                        broke = "answer too long" if len(data) > MAX_BYTES else "timed out"
                        break
        except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout) as e:
            broke, risk = type(e).__name__, 0
        except Exception as e:
            broke = type(e).__name__
        self._http.cookies.clear()
        if broke:
            raise fail(Down, f"{self.label}: {broke}", risk)
        try:
            reply = self.collect(events(data)) if status == 200 and body and body.get("stream") else json.loads(data); reply = scrub(reply, secret.value) if len(secret.value) >= 8 else reply      # shorter ones are placeholders such as EMPTY
            if isinstance(reply, list) and len(reply) == 1:      # Gemini wraps some errors in a list
                reply = reply[0]
        except (ValueError, RecursionError, KeyError, IndexError, TypeError, AttributeError):
            reply = None
        if status == 200 and isinstance(reply, dict) and not (reply.get("error") and len(reply) == 1):
            return reply
        if 300 <= status < 400:
            raise fail(Down, f"{self.label}: redirect refused")
        if status == 200:
            raise fail(Down, f"{self.label}: unreadable answer", risk)
        err = reply.get("error") if isinstance(reply, dict) else None
        err = err if isinstance(err, dict) else {}
        codes = {str(err.get(k)) for k in ("code", "type") if err.get(k)}
        own = self.judge(status, err, reply)
        if isinstance(own, dict):
            return own
        if own:
            raise fail(own[0], blur(own[1]))
        if status in (401, 403) or "API_KEY_INVALID" in str(err) or "API key not valid" in str(err):     # Gemini may say 400
            raise fail(KeyRejected, f"{self.label} does not accept this key ({status})")
        if codes & REFUSED:
            return {"refused": (codes & REFUSED).pop(), "error": err}
        why = f"{self.label} {status} " + blur(f"{' '.join(sorted(codes))}: {err.get('message', '')}")
        if status in (408, 504):
            raise fail(Down, why, risk)
        raise fail(Down if status >= 500 or codes & OVERLOADED else LimitReached, why)


def events(data):
    """What a stream of server-sent events says, in order. A line that begins with a colon only keeps the connection open."""
    out = []
    for part in re.split(rb"\r?\n\r?\n", bytes(data)):
        text = b"\n".join(line[5:].strip() for line in part.splitlines() if line.startswith(b"data:"))
        if text and text != b"[DONE]":
            out.append(json.loads(text))
    return out


def scrub(x, key):
    """Take the key out of everything a provider sends back, in any form it may be echoed."""
    if isinstance(x, dict):
        return {scrub(k, key): scrub(v, key) for k, v in x.items()}
    if isinstance(x, list):
        return [scrub(v, key) for v in x]
    if isinstance(x, str):
        for form in (key, urllib.parse.quote(key, safe=""), base64.b64encode(key.encode()).decode(), *(p for p in key.split(".") if len(p) >= 16)):
            x = x.replace(form, "[key]")
    return x


def blur(text):
    """For error messages: also anything shaped like a key, half-masked ones included (sk-ab***yz)."""
    return re.sub(r"\b(sk-|AIza|AQ\.)[\w.*…-]{4,}|\S*\*{3,}\S*", "[key]", text)


def blocks(prompt, pictures=None):
    """Each step of a turn in a block of its own, so that the next step or turn reads the earlier ones from the cache. The words stay the same."""
    parts = re.split(r"(?=\n\nYOUR ANSWER IN (?:STEP|QUICK TURN) \d+\n|\n\n(?:ROUND|TURN) \d+(?:, TALK)?\nYou are )", prompt)
    out, left = [], dict(pictures or {})
    for p in parts:
        at = 0
        for m in re.finditer(r"\[picture (\d{1,9})\]", p) if left else ():      # a picture stands right after the place that names it first
            if png := left.pop(int(m[1]), None):
                out += [{"type": "text", "text": p[at:m.end()]}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": png}}]
                at = m.end()
        if p[at:].strip():
            out.append({"type": "text", "text": p[at:]})
    return out


def pieces(part):
    """What one message of a talk (engine.talk) says, with the pictures that are new in it. One that only the agent's own answer names comes at the end."""
    named = {int(n) for n in re.findall(r"\[picture (\d{1,9})\]", part["content"])}
    rest = "".join(f"\n[picture {n}]" for n in part["pictures"] if n not in named)
    return blocks(part["content"] + rest, part["pictures"])


class AnthropicAPI(KeyedAPI):
    id, env, hour = "anthropic", "ANTHROPIC_API_KEY", True
    base, path, listing = "https://api.anthropic.com", "/v1/messages", "/v1/models?limit=1000"

    def auth(self, key):
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}

    def body(self, model, effort, most, system, prompt):
        old = models.find(self.id, model).get("budget")        # models before 4.6 take a token budget instead
        think = {"type": "enabled", "budget_tokens": max(1024, most // 2)} if old else {"type": "adaptive"}
        return {"model": model, "max_tokens": most, "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                "thinking": {**think, "display": "summarized"}, **({"output_config": {"effort": effort}} if effort else {}),
                "messages": [{"role": "user", "content": prompt}]}

    def flow(self, body):
        body["stream"] = True

    def collect(self, events):
        r, done = {}, False
        for e in events:
            if e["type"] == "error":
                return {"error": e["error"]}
            if e["type"] == "message_start":
                r = e["message"]; r["content"] = []
            elif e["type"] == "content_block_start":
                r["content"].append(e["content_block"])
            elif e["type"] == "content_block_delta":
                b, d = r["content"][e["index"]], e["delta"]
                for k in ("text", "thinking", "signature"):
                    if k in d:
                        b[k] = (b.get(k) or "") + d[k]
            elif e["type"] == "message_delta":
                r.update(e["delta"]); r["usage"] = {**r.get("usage", {}), **(e.get("usage") or {})}
            done = done or e["type"] == "message_stop"
        return r if done else None                       # cut off on the way

    def sees(self, model):
        return True

    def keeps(self, model):
        return not models.find(self.id, model).get("budget")      # those before 4.6 forget the reasoning of earlier turns

    def show(self, body, parts):
        body["messages"][0]["content"] = parts

    def earlier(self, body, before):
        body["messages"][:0] = [{"role": b["role"], "content": back(b, "content") or (pieces(b) if "pictures" in b else b["content"])} for b in before]

    def keep(self, body, prompt, model):
        m = body["messages"][-1]
        parts = m["content"] if isinstance(m["content"], list) else blocks(prompt)
        if parts:                                              # the next call finds this mark by itself, as long as it adds fewer than 20 blocks
            m["content"] = [*parts[:-1], {**parts[-1], "cache_control": {"type": "ephemeral"}}]

    def longer(self, body):
        """Keep it for an hour and not for 5 minutes, at 2 times the price of plain input. All marks, because the longer ones must stand first."""
        for part in (*body["system"], *(p for m in body["messages"] if isinstance(m["content"], list) for p in m["content"])):
            if "cache_control" in part:
                part["cache_control"] = {"type": "ephemeral", "ttl": "1h"}

    def read(self, r):
        # A refusal or a cut-off answer comes back as is; the engine logs the turn as lost.
        return ("".join(b["text"] for b in r["content"] if b["type"] == "text"),
                "\n\n".join(b["thinking"] for b in r["content"] if b["type"] == "thinking" and b["thinking"]), r.get("usage") or {}, r["stop_reason"])


class OpenAIAPI(KeyedAPI):
    """The Responses API."""
    id, env = "openai", "OPENAI_API_KEY"
    base, path = "https://api.openai.com/v1", "/responses"

    def flow(self, body):
        body["stream"] = True

    def collect(self, events):
        return next((e["response"] for e in reversed(events) if e.get("type") in ("response.completed", "response.incomplete", "response.failed")), None)

    def body(self, model, effort, most, system, prompt):
        m = models.find(self.id, model)
        b = {"model": model, "store": False, "service_tier": "default", "max_output_tokens": most}      # "default" is the normal price
        first = {"type": "input_text", "text": system}
        if effort:
            b["reasoning"] = {"effort": effort, "summary": "auto"}
        if m["cache_write"] > m["in"]:                         # writes cost extra, so cache only the part that repeats
            b["prompt_cache_options"] = {"mode": "explicit"}
            first["prompt_cache_breakpoint"] = {"mode": "explicit"}
        return {**b, "input": [{"role": "developer", "content": [first]}, {"role": "user", "content": prompt}]}

    def keeps(self, model):
        """From GPT-5.6 on. Older ones leave out the reasoning of earlier turns, whatever they are sent."""
        return float((re.match(r"gpt-(\d+(?:\.\d+)?)", model) or [0, 0])[1]) >= 5.6

    def earlier(self, body, before):
        body["input"][1:1] = [x for b in before for x in back(b, "output") or [{"role": b["role"], "content": self.marked(blocks(b["content"])) if "pictures" in b and "prompt_cache_options" in body else b["content"]}]]
        if self.keeps(body["model"]) and "reasoning" in body:
            body["reasoning"]["context"] = "all_turns"

    @staticmethod
    def marked(parts):
        """It looks only where this call has a mark, at the last 50 of them."""
        mark = {"prompt_cache_breakpoint": {"mode": "explicit"}}
        return [{"type": "input_text", "text": b["text"], **(mark if i >= len(parts) - 40 else {})} for i, b in enumerate(parts)]

    def keep(self, body, prompt, model):
        if "prompt_cache_options" in body and (parts := blocks(prompt)):
            body["input"][-1]["content"] = self.marked(parts)

    def read(self, r):
        parts = [c for o in r["output"] if o["type"] == "message" for c in o["content"]]
        stop = (r.get("incomplete_details") or {}).get("reason") or r["status"]
        if any(c["type"] == "refusal" for c in parts) or (r.get("error") or {}).get("code") in REFUSED:
            stop = "refusal"
        u = r.get("usage") or {}
        d = u.get("input_tokens_details") or {}
        return ("".join(c["text"] for c in parts if c["type"] == "output_text"),
                "\n\n".join(s["text"] for o in r["output"] if o["type"] == "reasoning" for s in o.get("summary") or []),
                split(u.get("input_tokens"), d.get("cached_tokens"), d.get("cache_write_tokens"), u.get("output_tokens"),
                      (u.get("output_tokens_details") or {}).get("reasoning_tokens")), stop)


class GeminiAPI(KeyedAPI):
    """The Interactions API."""
    id, env = "gemini", "GEMINI_API_KEY"
    base, path, listing = "https://generativelanguage.googleapis.com/v1beta", "/interactions", "/models?pageSize=1000"

    def auth(self, key):
        return {"x-goog-api-key": key, "api-revision": "2026-05-20"}

    def body(self, model, effort, most, system, prompt):
        return {"model": model, "store": False, "system_instruction": system, "input": prompt,
                "generation_config": {"max_output_tokens": most, "thinking_level": effort, "thinking_summaries": "auto"}}

    def keeps(self, model):
        return True

    def earlier(self, body, before):
        said = lambda kind, t: {"type": kind, "content": [{"type": "text", "text": t}]}
        body["input"] = [x for b in before for x in back(b, "steps") or [said("user_input" if b["role"] == "user" else "model_output", b["content"])]] + [said("user_input", body["input"])]

    def read(self, r):
        def text(kind, part):
            return [c["text"] for s in r.get("steps") or [] if s["type"] == kind for c in s.get(part) or [] if c["type"] == "text"]
        stop = r["status"]
        if (r.get("error") or {}).get("code") in REFUSED:
            stop = "refusal"
        u = r.get("usage") or {}
        out = u.get("total_output_tokens")
        return ("".join(text("model_output", "content")), "\n\n".join(text("thought", "summary")),
                split(u.get("total_input_tokens"), u.get("total_cached_tokens"), 0,
                      None if out is None else out + (u.get("total_thought_tokens") or 0), u.get("total_thought_tokens")), stop)


class ChatAPI(KeyedAPI):
    """The chat format the open-weight makers share. None of them offers a switch against storage."""
    path, limit = "/chat/completions", "max_tokens"
    thinking = {"thinking": {"type": "enabled"}}

    def body(self, model, effort, most, system, prompt):
        return {"model": model, self.limit: most, **self.thinking, **({"reasoning_effort": effort} if effort else {}),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}

    USAGE = {"stream_options": {"include_usage": True}}

    def flow(self, body):
        body.update(stream=True, **self.USAGE)

    def collect(self, events):
        r, said, why = {}, {"role": "assistant", "content": ""}, None
        for e in events:
            if e.get("error"):
                return {"error": e["error"]}
            r = {**r, **{k: v for k, v in e.items() if k != "choices" and v is not None}}
            for c in (e.get("choices") or [])[:1]:
                for k, v in (c.get("delta") or {}).items():
                    if isinstance(v, str) and k != "role":
                        said[k] = said.get(k, "") + v
                why = c.get("finish_reason") or why; r["usage"] = c.get("usage") or r.get("usage")
        return {**r, "choices": [{"index": 0, "message": said, "finish_reason": why}]} if why else None

    REASONED = ("reasoning_content",)                      # the fields of a reply that hold its reasoning, to be sent back as they came

    def earlier(self, body, before):
        body["messages"][1:1] = [{"role": b["role"], "content": self.seen(pieces(b)) if b.get("pictures") else b["content"], **self.reasoned(b, body["model"])} for b in before]

    def reasoned(self, b, model):
        said = back(b, "choices", 0, "message") if "tokens" in b else None
        return {k: said[k] for k in self.REASONED if isinstance(said, dict) and said.get(k)}

    def read(self, r):
        c, u = r["choices"][0], r.get("usage") or {}
        d = u.get("prompt_tokens_details") or {}
        return (c["message"].get("content") or "", c["message"].get("reasoning_content") or "",
                split(u.get("prompt_tokens"), d.get("cached_tokens"), d.get("cache_write_tokens"), u.get("completion_tokens"),
                      (u.get("completion_tokens_details") or {}).get("reasoning_tokens")), c["finish_reason"])


class DeepSeekAPI(ChatAPI):
    id, env, base = "deepseek", "DEEPSEEK_API_KEY", "https://api.deepseek.com"


class MoonshotAPI(ChatAPI):
    id, env, base = "moonshot", "MOONSHOT_API_KEY", "https://api.moonshot.ai/v1"
    limit, thinking = "max_completion_tokens", {}          # K3 always reasons and rejects the switch

    def keeps(self, model):
        return True


class ZaiAPI(ChatAPI):
    id, env, base = "zai", "ZAI_API_KEY", "https://api.z.ai/api/paas/v4"
    USAGE = {}                                             # it always says at the end what was used

    def keeps(self, model):
        return model != "glm-4.6"                          # the switch below came with 4.7

    def earlier(self, body, before):
        super().earlier(body, before)
        if self.keeps(body["model"]):
            body["thinking"] = {**body["thinking"], "clear_thinking": False}

    def verify(self, key=None):
        # Z.ai does not document its model list. It checks the key before the address, so 404 means the key is good.
        try:
            return super().verify(key)
        except LimitReached as e:
            if isinstance(e, KeyRejected) or f"{self.label} 404" not in str(e):
                raise
        return set(models.CATALOG[self.id]["models"])


# The maker's name at OpenRouter, and its own servers there. ELSEWHERE: models that the maker does not serve there itself, so others do, at the maker's price at most.
OPENROUTER = {"anthropic": ("anthropic", "anthropic"), "openai": ("openai", "openai"), "gemini": ("google", "google-ai-studio"), "deepseek": ("deepseek", "deepseek"), "moonshot": ("moonshotai", "moonshotai"), "zai": ("z-ai", "z-ai")}
ELSEWHERE = {"deepseek-v4-pro", "glm-5.1", "glm-5", "glm-4.7", "glm-4.6"}        # 24 Dec 2026
SLUGS = {"deepseek-flash": "deepseek-v4.1-flash-1214"}


def there(company, model):
    """What a model is called at OpenRouter."""
    m = models.CATALOG[company]["models"].get(model) or {}
    if m.get("slug") or company not in OPENROUTER:
        return m.get("slug") or OpenRouterFree.AT[model][0]
    return f"{OPENROUTER[company][0]}/" + (re.sub(r"-(\d+)-(\d+)$", r"-\1.\2", model) if company == "anthropic" else SLUGS.get(model, model))


def through(listed):
    """Every model here that an OpenRouter account can use, by the names on its list."""
    return [k for c in (*OPENROUTER, "openrouter-free", "openrouter") for k, m in models.CATALOG[c]["models"].items() if not m.get("also") and there(c, k) in listed]


class OpenRouterAPI(ChatAPI):
    """Models through OpenRouter, for people who linked their account there. Those of the companies in OPENROUTER come from the maker's own servers at
    the maker's own price at most. "openrouter" is every other model: whoever serves it there answers, for little more than its listed price at most. Never another model instead."""
    base, REASONED = "https://openrouter.ai/api/v1", ("reasoning_details",)

    def keeps(self, model):
        """Where the maker does so without a switch, since OpenRouter does not hand such a switch on."""
        return self.id in ("gemini", "moonshot") or model.startswith("glm-5.4")

    def __init__(self, company, cfg, key, _base=None):
        self.id, self.env = company, "no OpenRouter key"
        super().__init__(cfg, key=key, _base=_base)
        self.label = "OpenRouter"

    def auth(self, key):
        return {**super().auth(key), "x-openrouter-metadata": "enabled"}

    def check(self, reply, cost):
        """The owner of an account can set filters, plugins and keys of their own there, and these could change what an agent reads or says.
        OpenRouter reports them with every answer; one that comes without the report is not used either."""
        how = reply.get("openrouter_metadata")
        why = ("OpenRouter did not say how it handled the call" if not isinstance(how, dict) or how.get("is_byok") not in (True, False) else
               "The linked OpenRouter account used a provider key of its own. Turn it off there for this site's key" if how["is_byok"] else
               "The linked OpenRouter account has a filter or plugin that can change messages. Turn it off there for this site's key" if how.get("pipeline") else "")
        if why:
            raise fail(LimitReached, why, cost)

    def verify(self, key=None):
        """All that this account can use, whatever the company."""
        return set(through({m.get("id") for m in self._send("GET", self.listing, None, 0, self._key).get("data") or []}))

    def servers(self, model):
        return {"only": [OPENROUTER[self.id][1]], "allow_fallbacks": False} if self.id in OPENROUTER and model not in ELSEWHERE else {"allow_fallbacks": True}

    def other(self, said, model):
        tail = lambda m: there(self.id, m).split("/")[-1]
        return said != tail(model) and plain(said) not in (model, tail(model)) and plain(said) in {tail(m) for m in models.CATALOG[self.id]["models"]}

    def body(self, model, effort, most, system, prompt):
        m, room = models.find(self.id, model), models.ROOM.get(self.id, 1)
        first = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}] if self.id == "anthropic" and system else system
        return {"model": there(self.id, model), "max_tokens": most, "service_tier": "default", **({"reasoning": {"effort": effort}} if effort else {"reasoning": {"enabled": True}} if m["reasoning"] != "none" else {}),
                "provider": {**self.servers(model), "max_price": {"prompt": m["in"] * room, "completion": m["out"] * room}},
                "plugins": [{"id": x, "enabled": False} for x in ("web", "response-healing", "context-compression")],       # an account can turn them on for every call
                "messages": [*([{"role": "system", "content": first}] if system or self.id != "openrouter" else []), {"role": "user", "content": prompt}]}

    def keep(self, body, prompt, model):
        """The others do it unasked."""
        m = body["messages"][-1]
        if self.id == "anthropic" and (parts := m["content"] if isinstance(m["content"], list) else blocks(prompt)):
            m["content"] = [*parts[:-1], {**parts[-1], "cache_control": {"type": "ephemeral"}}]

    def read(self, r):
        text, _, usage, stop = super().read(r)
        return text, r["choices"][0]["message"].get("reasoning") or "", usage, stop

    def sees(self, model):
        return self.id in ("anthropic", "gemini") or self.id == "openai" and "oss" not in model or bool(models.find(self.id, model).get("sees"))

    @staticmethod
    def seen(parts):
        return [b if b["type"] == "text" else {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b["source"]["data"]}} for b in parts]

    def show(self, body, parts):
        body["messages"][1]["content"] = self.seen(parts)

    def price(self, model, usage, reply):
        paid = reply["usage"].get("cost")
        return float(paid) if type(paid) in (int, float) and paid >= 0 else super().price(model, usage, reply) * models.ROOM.get(self.id, 1)

    def kind(self, model, reply):
        """Raw only if the maker says that it gives raw reasoning and OpenRouter does not call it a summary."""
        shown = {d.get("type") for d in reply["choices"][0]["message"].get("reasoning_details") or []}
        return "raw" if super().kind(model, reply) == "raw" and "reasoning.summary" not in shown else "summary"

    def judge(self, status, err, reply=None):
        if status == 402 or status == 403 and "limit" in str(err.get("message", "")).lower():
            return LimitReached, "The linked OpenRouter account has no credit left, or its limit for this site is reached"
        if status == 404 and "endpoint" in str(err.get("message", "")).lower():
            return LimitReached, "OpenRouter has no server for this model now that fits its listed price and the privacy settings of the linked account"
        if status == 403 and ((reply or {}).get("openrouter_metadata") or {}).get("pipeline"):       # their filter, not the model's refusal
            return LimitReached, "A filter in the linked OpenRouter account blocked the call. Turn it off there for this site's key"
        if status == 403:
            return {"refused": "moderation", "error": err}


class OpenRouterFree(OpenRouterAPI):
    """Models that cost nothing there. Those in AT are asked at one server that stores nothing; the others are served by whoever offers them, who may keep what is
    sent. OpenRouter allows 50 such calls a day, or 1,000 after a payment."""
    AT = {"glm-5.3-free": ("z-ai/glm-5.3:free", "decart")}

    def __init__(self, cfg, key, _base=None):
        self.id, self.env = "openrouter-free", "no OpenRouter key"
        ChatAPI.__init__(self, cfg, key=key, _base=_base)
        self.label = "OpenRouter"

    def servers(self, model):
        return {"only": [self.AT[model][1]], "allow_fallbacks": False, "zdr": True, "data_collection": "deny"} if model in self.AT else super().servers(model)


def back(b, *path):
    """A part of an earlier reply just as it came, or None if it is not there."""
    try:
        x = json.loads(b.get("raw") or "null")
        for k in path:
            x = x[k]
        return x or None
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def split(total, read, write, out, reasoning):
    """Token counts under Anthropic's names; the others count cached tokens inside the total."""
    if total is None or out is None:
        return {}
    read, write = read or 0, write or 0
    return {"input_tokens": max(0, total - read - write), "cache_read_input_tokens": read, "cache_creation_input_tokens": write,
            "output_tokens": out, "reasoning_tokens": reasoning}


PROVIDERS = {c.id: c for c in (AnthropicAPI, OpenAIAPI, GeminiAPI, DeepSeekAPI, MoonshotAPI, ZaiAPI)}
