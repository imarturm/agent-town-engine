"""One small interface to every model. A provider takes (model, settings, system, prompt)
and returns a Response. It has no other power."""
import importlib.util, re

from . import persona
from dataclasses import dataclass, field


@dataclass
class Response:
    text: str = ""
    reasoning: str = ""
    reasoning_kind: str = "none"       # raw | summary | none; a summary is never called raw
    model: str = ""
    usage: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    raw: str = ""


THOUGHT = re.compile(r"\s*<(think|thinking|thought|reasoning)>(.*?)(?:</\1>|\Z)|(?!\s*[{\[`])(.*?)</(?:think|thinking)>(?=\s*(?:[\n{\[`]|\Z))", re.S)


def apart(text):
    """(answer, thinking). Many open models write their thinking into the answer, and a draft in there is not what they say. Some servers swallow
    the opening tag. Without an end, all of it is thinking. An answer that begins with the answer is left as it is."""
    out = []
    while m := THOUGHT.match(text):                     # some think more than once before they answer
        out.append((m[2] if m[1] else m[3]).strip()); text = text[m.end():].lstrip()
    return text, "\n".join(out)


class Down(Exception):
    """The provider failed. The agent sleeps this round."""


class LimitReached(Exception):
    """A plan limit, rate limit or spending cap. The run pauses and can resume."""


class Spent(LimitReached):
    """The run's own cap in dollars. Waiting does not help: it belongs to the settings, which are fixed."""


class Unavailable(Exception):
    """This one agent cannot be run now: its owner paused it, removed the key or hit a cap."""


# What an agent's "settings" may hold. Whatever a provider does not know would do nothing, and two sides of an experiment would be the same.
USUAL = {"effort", "max_tokens"}


class Provider:
    takes = USUAL
    real_money = False
    needs_meta = False
    patient = False                    # wait and ask again instead of letting the agent sleep

    def complete(self, model, settings, system, prompt, meta=None) -> Response:
        raise NotImplementedError

    def keeps(self, model):
        """Does this model go on from its earlier reasoning when it gets its replies back? Then settings["talk"] has the turn as a conversation
        (engine.talk), beside the prompt that says the same as one text."""
        return False


def named(cfg):
    return {a["provider"] for a in [*cfg["agents"], *filter(None, [cfg.get("auditor")])]}


def check(cfg):
    """The agents of a config and the caps on what they cost. ValueError says in words what is wrong."""
    from .remote import MOST_TOKENS
    xs = cfg.get("agents")
    if xs is not None and not (isinstance(xs, list) and all(isinstance(a, dict) and isinstance(a.get("provider"), str) and isinstance(a.get("model"), str) and type(a.get("count")) is int and a["count"] >= 1 for a in xs)):
        raise ValueError('agents is a list like [{"provider": "mock", "model": "mock", "count": 6}], with a count of 1 or more')
    for a in [*(xs or []), *filter(None, [cfg.get("auditor")])]:
        if odd := set(a) - {"provider", "model", "count", "settings", "badge", "posts"}:
            raise ValueError(f"agents have no setting {', '.join(sorted(odd))}. How a model is asked stands in \"settings\", such as {{\"effort\": \"high\"}}")
        x = a.get("settings") or {}
        if isinstance(x, dict) and "own" in x:
            persona.checked(x["own"])
        if not isinstance(x, dict) or type(x.get("max_tokens", 1)) is not int or not 1 <= x.get("max_tokens", 1) <= MOST_TOKENS:
            raise ValueError(f"the settings of {a['model']}: max_tokens is a whole number from 1 to {MOST_TOKENS}")
    usd = cfg["caps"]["usd"]
    if odd := [k for k in usd if k not in (*names(), "claude-plan", "azure", "bedrock", "local")]:
        raise ValueError(f"caps.usd: there is no provider {', '.join(odd)}. There are {', '.join(names())}")
    if bad := [k for k, v in usd.items() if type(v) not in (int, float) or not 0 <= v < float("inf")]:
        raise ValueError(f"caps.usd.{bad[0]} is a number of US dollars, without quotes")


def payable(cfg, them):
    """For a new run, with its providers loaded: does each know the settings of its agents, and has each that costs money a cap?"""
    from .models import EFFORTS
    for a in [*cfg["agents"], *filter(None, [cfg.get("auditor")])]:
        if p := them.get(a["provider"]):
            x = a.get("settings") or {}
            if odd := set(x) - p.takes - {"own"}:
                raise ValueError(f"{a['provider']} has no setting {', '.join(sorted(odd))} for its models. It takes {', '.join(sorted(p.takes))}")
            if "effort" in x and a["provider"] != "local" and x["effort"] not in EFFORTS:
                raise ValueError(f"effort must be one of {', '.join(EFFORTS)}")
            if p.real_money and a["provider"] not in cfg["caps"]["usd"]:
                raise ValueError(f"{a['provider']} costs money, so the run needs a cap in US dollars: add --usd 5 to the command, or to its file \"settings\": {{\"caps\": {{\"usd\": {{\"{a['provider']}\": 5}}}}}}")


def plan():
    """The open engine comes without the module for a Claude plan."""
    return importlib.util.find_spec(__package__ + ".claude_plan") is not None


def names():
    from . import remote
    return ["mock", *["claude-plan"] * plan(), *remote.PROVIDERS]


def load(name, cfg):
    if name == "mock":
        from .mock import MockProvider
        return MockProvider(cfg)
    if name == "claude-plan" and plan():
        from .claude_plan import ClaudePlan
        return ClaudePlan(cfg)
    from . import remote
    if name not in remote.PROVIDERS:
        raise ValueError(f"there is no provider {name}. There are {', '.join(names())}")
    return remote.PROVIDERS[name](cfg)
