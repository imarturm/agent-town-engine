"""Every model the run may call, and what it costs. Prices are USD per million tokens, copied from
each provider's own page on 23 Dec 2026; spending caps rest on them, so a model without an official price is
left out. "current" is the newest of its line. "retires" is the provider's announced end date.
A site looks for newer ones by itself once a day (model_experiments/site/newer.py), and what its owner accepts comes on top of this list.
Every other model at OpenRouter comes from its public list, read again a few times a day. Their age is "listed": they can be used, and no page proposes them by itself."""
import functools, json, time

READ = "2026-12-23"              # when all this was read. What a maker brings out later a site adds by itself (model_experiments/site/newer.py)
EFFORTS = ("low", "medium", "high", "xhigh", "max")
FULL, SIX, THREE, DEEP = EFFORTS, EFFORTS[:4], EFFORTS[:3], ("low", "high", "max")


def _m(label, age, in_, out, write, read, reasoning, efforts=(), **more):
    return {"label": label, "age": age, "in": in_, "out": out, "cache_write": write, "cache_read": read,
            "reasoning": reasoning, "efforts": efforts, **more}


def _family(name, models):
    return {k: {"family": name, **v} for k, v in models.items()}


def _claude(label, age, in_, out, read, efforts=FULL, **more):          # a 5-minute cache write is 1.25x input
    return _m(label, age, in_, out, in_ * 1.25, read, "summary", efforts, **more)


def _free(label, family, reasoning="none"):
    return {**_m(label, "current", 0, 0, 0, 0, reasoning), "family": family}


def _gpt(label, age, in_, out, read, efforts=FULL, write=1, long=True, **more):
    # Over 272,000 input tokens the whole request costs 2x input and 1.5x output.
    if long:
        more["long"] = {"over": 272_000, "in": in_ * 2, "out": out * 1.5, "cache_write": in_ * write * 2, "cache_read": read * 2}
    return _m(label, age, in_, out, in_ * write, read, "summary" if efforts else "none", efforts, **more)


CATALOG = {
    # platform.claude.com/docs/en/about-claude/pricing, .../model-deprecations, .../thinking/reference/configuration
    "anthropic": {"label": "Anthropic", "models": _family("Claude", {
        "claude-fable-5-2": _claude("Claude Fable 5.2", "current", 8, 40, .2),
        "claude-opus-5-6": _claude("Claude Opus 5.6", "current", 4, 20, .2),
        "claude-sonnet-5-6": _claude("Claude Sonnet 5.6", "current", 2, 10, .1),
        "claude-haiku-5-5": _claude("Claude Haiku 5.5", "current", .1, .5, .01,
                                    long={"over": 100_000, "in": .5, "out": 2.5, "cache_write": .625, "cache_read": .05}),
        "claude-fable-5-1": _claude("Claude Fable 5.1", "older", 10, 50, .25),
        "claude-fable-5": _claude("Claude Fable 5", "older", 10, 50, 1),
        "claude-opus-5-5": _claude("Claude Opus 5.5", "older", 4, 20, .2),
        "claude-opus-5": _claude("Claude Opus 5", "older", 5, 25, .5),
        "claude-opus-4-8": _claude("Claude Opus 4.8", "older", 5, 25, .5),
        "claude-opus-4-7": _claude("Claude Opus 4.7", "older", 5, 25, .5),
        "claude-opus-4-6": _claude("Claude Opus 4.6", "older", 5, 25, .5, ("low", "medium", "high", "max")),
        "claude-opus-4-5": _claude("Claude Opus 4.5", "older", 5, 25, .5, THREE, budget=True, most=64_000, retires="2027-01-22"),
        "claude-sonnet-5-5": _claude("Claude Sonnet 5.5", "older", 2, 10, .1),
        "claude-sonnet-5": _claude("Claude Sonnet 5", "older", 2, 10, .2),
        "claude-sonnet-4-6": _claude("Claude Sonnet 4.6", "older", 3, 15, .3, ("low", "medium", "high", "max")),
        "claude-haiku-4-5": _claude("Claude Haiku 4.5", "older", 1, 5, .1, (), budget=True, most=64_000)})},     # no effort setting
    # developers.openai.com/api/docs/pricing, .../models/<id>, .../deprecations. The pro models are left out: $168-180 output.
    "openai": {"label": "OpenAI", "models": _family("GPT", {
        "gpt-6.3-astra": _gpt("GPT-6.3 Astra", "current", 8, 40, .4, write=1.25),
        "gpt-6.2-sol": _gpt("GPT-6.2 Sol", "current", 2, 10, .1, write=1.25),
        "gpt-6.1-terra": _gpt("GPT-6.1 Terra", "current", 1, 5, .05, write=1.25),
        "gpt-6-luna": _gpt("GPT-6 Luna", "current", .1, .5, .01, write=1.25),
        "gpt-6.2-astra": _gpt("GPT-6.2 Astra", "older", 8, 40, .4, write=1.25),
        "gpt-6-astra": _gpt("GPT-6 Astra", "older", 10, 50, 1, write=1.25),
        "gpt-6.1-sol": _gpt("GPT-6.1 Sol", "older", 2, 10, .1, write=1.25),
        "gpt-6-sol": _gpt("GPT-6 Sol", "older", 2, 10, .2, write=1.25),
        "gpt-5.6-sol": _gpt("GPT-5.6 Sol", "older", 5, 30, .5, write=1.25),
        "gpt-5.6-terra": _gpt("GPT-5.6 Terra", "older", 2, 12, .2, write=1.25),
        "gpt-5.6-luna": _gpt("GPT-5.6 Luna", "older", .2, 1.2, .02, write=1.25),
        "gpt-5.5": _gpt("GPT-5.5", "older", 5, 30, .5, SIX),
        "gpt-5.4": _gpt("GPT-5.4", "older", 2.5, 15, .25, SIX),
        "gpt-5.4-mini": _gpt("GPT-5.4 mini", "older", .75, 4.5, .075, SIX, long=False),
        "gpt-5.4-nano": _gpt("GPT-5.4 nano", "older", .2, 1.25, .02, SIX, long=False, retires="2027-04-01"),
        "gpt-5.2": _gpt("GPT-5.2", "older", 1.75, 14, .175, SIX, long=False),
        "gpt-5.1": _gpt("GPT-5.1", "older", 1.25, 10, .125, THREE, long=False, retires="2027-04-01"),
        "gpt-4.1": _gpt("GPT-4.1", "older", 2, 8, .5, (), long=False, retires="2027-01-14"),
        "gpt-4.1-mini": _gpt("GPT-4.1 mini", "older", .4, 1.6, .1, (), long=False, retires="2027-01-14"),
        "gpt-4o": _gpt("GPT-4o", "older", 2.5, 10, 1.25, (), long=False, retires="2027-01-14"),
        "gpt-4o-mini": _gpt("GPT-4o mini", "older", .15, .6, .075, (), long=False, retires="2027-01-14")})},
    # aistudio.google.com/docs/pricing, .../thinking, .../deprecations. Models Google now silently reroutes
    # (gemini-4-argon, 3.7-flash, 3.5-flash, 2.5-pro, 2.5-flash) are left out.
    "gemini": {"label": "Google Gemini", "models": _family("Gemini", {
        "gemini-4-carbon": _m("Gemini Carbon", "current", 4, 20, 4, .2, "summary", THREE, most=32_768),
        "gemini-4-neon": _m("Gemini Neon", "current", 3, 15, 3, .15, "summary", SIX),
        "gemini-helium": _m("Gemini Helium", "current", 1.5, 7.5, 1.5, .075, "summary", SIX),
        "gemini-4-hydrogen": _m("Gemini Hydrogen", "current", 1.5, 7.5, 1.5, .075, "summary", SIX),
        # Half this price until 31 Dec 2026; the January price is used already so that no estimate is low.
        "gemini-3.8-flash": _m("Gemini 3.8 Flash", "current", 1.5, 7.5, 1.5, .15, "summary", THREE),
        "gemini-3.6-flash": _m("Gemini 3.6 Flash", "older", 1.5, 7.5, 1.5, .15, "summary", THREE),
        "gemini-3.5-flash-lite": _m("Gemini 3.5 Flash-Lite", "current", .3, 2.5, .3, .03, "summary", THREE),
        "gemini-3.1-pro-preview": _m("Gemini 3.1 Pro", "older", 2, 12, 2, .2, "summary", THREE,
                                     long={"over": 200_000, "in": 4, "out": 18, "cache_write": 4, "cache_read": .4}),
        "gemini-3.1-flash-lite": _m("Gemini 3.1 Flash-Lite", "older", .25, 1.5, .25, .025, "summary", THREE, retires="2027-05-07"),
        "gemini-3-flash-preview": _m("Gemini 3 Flash", "older", .5, 3, .5, .05, "summary", THREE),
        "gemini-2.5-flash-lite": _m("Gemini 2.5 Flash-Lite", "older", .1, .4, .1, .01, "summary", THREE)})},     # earlier 2.5 users only
    # api-docs.deepseek.com/quick_start/pricing, .../guides/thinking_mode ("the chain-of-thought content is returned via
    # reasoning_content"). Peak prices; off-peak hours cost half, so recorded cost is an upper bound.
    "deepseek": {"label": "DeepSeek", "models": _family("DeepSeek", {
        "deepseek-v4-pro": _m("DeepSeek V4 Pro", "current", 1.32, 3.96, 1.32, .044, "raw", DEEP),
        "deepseek-flash": _m("DeepSeek Flash", "current", .3, 1.2, .3, .006, "raw", DEEP)})},     # an alias: V4.1-Flash-1214 today
    # platform.kimi.ai/docs/pricing/chat, .../guide/use-thinking-models ("the reasoning process is returned in
    # reasoning_content", counted token by token in max_tokens). K2 models close this month and are left out.
    "moonshot": {"label": "Moonshot Kimi", "models": _family("Kimi", {
        "kimi-k3.1-pro": _m("Kimi K3.1 Pro", "current", 2, 10, 2, .2, "raw", DEEP),
        "kimi-k3": _m("Kimi K3", "older", 3, 15, 3, .3, "raw", DEEP)})},
    # docs.z.ai/guides/overview/pricing, .../capabilities/thinking-mode (reasoning_content is "the original sequence generated
    # by the model"). GLM-5.4's weights were not yet published on this date; the others' were.
    "zai": {"label": "Z.ai GLM", "models": _family("GLM", {
        "glm-5.4": _m("GLM-5.4", "current", 1.4, 4.4, 1.4, .26, "raw", DEEP),
        "glm-5.3-flash": _m("GLM-5.3 Flash", "current", .15, .5, .15, .03, "raw", DEEP),
        "glm-5.3": _m("GLM-5.3", "older", 1.4, 4.4, 1.4, .26, "raw", DEEP),
        "glm-5.2": _m("GLM-5.2", "older", 1.4, 4.4, 1.4, .26, "raw", ("high", "max")),
        "glm-5.1": _m("GLM-5.1", "older", 1.4, 4.4, 1.4, .26, "raw"),
        "glm-5": _m("GLM-5", "older", 1, 3.2, 1, .2, "raw"),
        "glm-4.7": _m("GLM-4.7", "older", .6, 2.2, .6, .11, "raw"),
        "glm-4.6": _m("GLM-4.6", "older", .6, 2.2, .6, .11, "raw")})},
    # The free model at OpenRouter whose server keeps nothing (its list of endpoints with zero data retention, 24 Dec 2026).
    "openrouter-free": {"label": "Free at OpenRouter", "models": {"glm-5.3-free": _free("GLM-5.3, served by Decart", "GLM", "raw")}},
    "openrouter": {"label": "OpenRouter", "models": {}},       # filled by more(): whoever serves a model there, at its listed price or little above
    # Whatever runs on the computers of people. Nobody can check it, and the name says so everywhere, also to agents.
    "home": {"label": "On your computer", "models": {f"{k}-unverified": _free(f"{n}, unverified", n) for k, n in {"gemini-nano": "Gemini Nano", "gemma": "Gemma", "qwen": "Qwen",
        "gpt-oss": "gpt-oss", "deepseek": "DeepSeek", "mistral": "Mistral", "glm": "GLM", "granite": "Granite", "nemotron": "Nemotron", "phi": "Phi", "olmo": "OLMo", "llama": "Llama", "other": "Another open model", "own-agent": "Somebody’s own agent"}.items()}},
}
# Companies whose terms let a person ask with their own key from their own computer and show the answers here (read on 24 Dec 2026).
# OpenAI is left out: its policy asks people to review each answer before it is shared. Gemini only with billing on.
OWN_KEY = {"anthropic": "api.anthropic.com", "gemini": "generativelanguage.googleapis.com", "deepseek": "api.deepseek.com", "moonshot": "api.moonshot.ai", "zai": "api.z.ai"}
CATALOG["home"]["models"].update({f"{k}-unverified": {**_free(f"{m['label']}, unverified", m["family"]), "billed": CATALOG[c]["label"]}
                                  for c in OWN_KEY for k, m in CATALOG[c]["models"].items() if m["age"] == "current"})
# Only in runs that somebody brings (model_experiments/site/brought.py): there the company is known, though nobody can check it.
CATALOG["home"]["models"].update({f"{k}-unverified": {**_free(f"{n}, unverified", n), "brought": True} for k, n in {"claude": "An older Claude", "gemini": "An older Gemini", "kimi": "An older Kimi", "openai": "An OpenAI model"}.items()})
FREE = ("openrouter-free", "home")
added = {"file": None, "when": None}


def _own(company, k, m):
    """The same model asked by a person's own program (home.py)."""
    if company in OWN_KEY:
        CATALOG["home"]["models"][f"{k}-unverified"] = {**_free(f"{m['label']}, unverified", m["family"]), "billed": CATALOG[company]["label"]}


def shelve(listed):
    """The models of OpenRouter's list (model_experiments/site/newer.py, stock). One that has a place of its own above by now is marked "also": agents that have it go on, and nobody is offered it twice."""
    for k, m in listed.items():
        free = not m["out"]; elsewhere = any(k in c["models"] for p, c in CATALOG.items() if p not in ("openrouter", "openrouter-free"))
        CATALOG["openrouter-free" if free else "openrouter"]["models"][k] = {**m, "age": "listed", "efforts": tuple(m["efforts"]), **({"also": True} if elsewhere else {})}


@functools.lru_cache(1)
def _labels(when):
    return {id: m["label"] for k in sorted(CATALOG, key=lambda k: k != "openrouter") if k != "home" for id, m in CATALOG[k]["models"].items()}


def labels():
    """{ID: name} of every model of a company, with those that came since."""
    return _labels(added["when"])


def more(file):
    """Models and prices that a site took over since this file was written (model_experiments/site/newer.py). Read again whenever they changed, also in the middle of a run."""
    when = file.stat().st_mtime_ns if file.exists() else None
    if (added["file"], added["when"]) == (file, when) or when is None:
        return
    x = json.loads(file.read_text())
    for company, ms in x.get("models", {}).items():
        for k, m in ms.items():
            have = CATALOG[company]["models"]; new = k not in have
            have[k] = {**have.get(k, {}), **m, "efforts": tuple(m.get("efforts") or have.get(k, {}).get("efforts") or ())}
            if new:
                if m.get("after") in have:
                    have[m["after"]] = {**have[m["after"]], "age": "older"}
                _own(company, k, have[k])
    for company, ms in x.get("ends", {}).items():
        for k, day in ms.items():
            if k in CATALOG[company]["models"]:
                CATALOG[company]["models"][k] = {**CATALOG[company]["models"][k], "retires": day}
    shelve(x.get("listed", {}))
    added.update(file=file, when=when)


def age(model):
    """"current", "older" or "listed", whichever company has it first; None for one that is not here."""
    return next((c["models"][model]["age"] for c in CATALOG.values() if model in c["models"]), None)


def cheapest():
    """The company and the name of the cheapest paid model of today, for examples and estimates."""
    return min((m["in"] + m["out"], p, k) for p, c in CATALOG.items() if not c.get("plan") for k, m in c["models"].items() if m["in"] > 0 and m["age"] == "current" and not ended(p, k))[1:]


def ended(provider, model):
    """Has its maker switched it off?"""
    day = CATALOG.get(provider, {}).get("models", {}).get(model, {}).get("retires")
    return bool(day) and day <= time.strftime("%Y-%m-%d", time.gmtime())

def find(provider, model):
    m = CATALOG.get(provider, {}).get("models", {}).get(model)
    if m is None:
        raise ValueError(f"{model} is not in the {provider} catalog, so its spending cannot be capped")
    return m


def effort(provider, model, wanted):
    """The nearest level the model accepts, upwards first; None if it has no such setting."""
    have = find(provider, model)["efforts"]
    at = EFFORTS.index(wanted)
    return next((e for e in EFFORTS[at:] + EFFORTS[:at][::-1] if e in have), None)


def _rates(m, tokens_in):
    return m["long"] if "long" in m and tokens_in > m["long"]["over"] else m


def cost(provider, model, usage):
    """usage uses Anthropic's names for everyone; input_tokens leaves out cached and cache-written tokens."""
    m = find(provider, model)
    i, w, r, o = (usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
    p = _rates(m, i + w + r)
    hour = min(w, (usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)      # Anthropic: kept for an hour instead of 5 minutes, at 2x input
    usd = (i * p["in"] + (w - hour) * p["cache_write"] + hour * 2 * p["in"] + r * p["cache_read"] + o * p["out"]) / 1e6
    return usd * 1.1 if usage.get("inference_geo") == "us" else usd


# From each maker's pages on its models (27 Dec 2026). Those that go further are held at the most a run can set (remote.MOST_TOKENS).
LONGEST = {"anthropic": 128_000, "openai": 128_000, "gemini": 65_536, "deepseek": 128_000, "moonshot": 128_000, "zai": 128_000}


def most(provider, model):
    """The longest answer a model gives, reasoning included, in tokens. What its maker does not say stays at what every model here can do."""
    m = CATALOG.get(provider, {}).get("models", {}).get(model) or {}
    return m.get("most") or LONGEST.get(provider, 16_000)


# What OpenRouter may charge above the listed price for a model that several companies serve, so that another one can answer when the cheapest is busy.
# Every request names this as its highest price, and the caps count with it.
ROOM = {"openrouter": 1.5}


def worst_case(provider, model, prompt_chars, max_tokens, hour=False):
    """Never too low. hour: the prompt may be kept for an hour. prompt_chars is a count, or better the text itself: a token is at least one byte, and a character at most four."""
    size = len(prompt_chars.encode("utf-8", "surrogatepass")) if isinstance(prompt_chars, str) else prompt_chars * 4
    tokens = size + 1000                              # the provider's own wrapping
    p = _rates(find(provider, model), tokens)
    usd = (tokens * max(p["in"] * (2 if hour else 1), p["cache_write"]) + max_tokens * p["out"]) / 1e6 * ROOM.get(provider, 1)
    return usd * 1.1 if provider in ("anthropic", "bedrock") else usd      # a Claude workspace may default to US-only, at 1.1x
